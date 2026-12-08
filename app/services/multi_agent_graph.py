import json
from typing import TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.domain.models import User
from app.domain.schemas import (
    ComplianceAssessment,
    DocumentClassification,
    ExtractedEntities,
    HumanReviewerChecklist,
    MultiAgentStep,
)
from app.repositories.multi_agent_repository import MultiAgentRunRepository
from app.services.llm_provider import LLMProvider
from app.services.multi_agent_provider import MultiAgentProvider
from app.services.observability import traced


class MultiAgentState(TypedDict, total=False):
    run_id: str
    document_id: int
    source_sha256: str
    document_type: str
    completed_steps: list[str]


class MultiAgentContext(TypedDict):
    document_text: str
    repository: MultiAgentRunRepository
    actor: User


_CLASSIFIER_PROMPT = (
    "Você é o Classifier. Classifique o tipo documental usando somente o texto. "
    "Use um dos valores válidos do schema e explique brevemente os sinais observados. "
    "A classificação é uma sugestão, não uma decisão."
)
_EXTRACTOR_PROMPT = (
    "Você é o Extractor. Extraia fornecedor, valor contratual explícito, datas/períodos "
    "e fatos-chave presentes no documento. Não estime valores nem invente campos ausentes."
)
_COMPLIANCE_PROMPT = (
    "Você é o Compliance. Faça apenas uma triagem documental preliminar: aponte "
    "inconsistências internas, lacunas explícitas e itens que uma pessoa deve conferir. "
    "Não aplique leis ou normas externas que não estejam no texto, não declare "
    "conformidade/inconformidade jurídica e não invente riscos. Se não houver achados "
    "documentais sustentados, retorne findings vazio e explique limites."
)
_REVIEWER_PROMPT = (
    "Você é o Reviewer. Gere uma lista curta e verificável para uma pessoa revisora, "
    "com base somente nos resultados anteriores. Não aprove, rejeite nem recomende "
    "uma decisão final."
)


def build_multi_agent_graph(
    provider: LLMProvider,
    checkpointer: BaseCheckpointSaver,
    max_output_tokens: int,
):
    agent_provider = MultiAgentProvider(provider, max_output_tokens)

    def run_step(
        step: MultiAgentStep,
        result_key: str,
        output_model: type,
        system_prompt: str,
        make_user_prompt,
    ):
        def node(
            state: MultiAgentState,
            runtime: Runtime[MultiAgentContext],
        ) -> dict[str, list[str]]:
            repository = runtime.context["repository"]
            actor = runtime.context["actor"]
            existing_results = repository.results(state["run_id"])
            if result_key in existing_results:
                return {"completed_steps": list(existing_results)}

            repository.begin_step(state["run_id"], step.value)
            user_prompt = make_user_prompt(state, runtime.context, existing_results)
            output = agent_provider.generate(
                output_model,
                system_prompt,
                user_prompt,
            )
            results = repository.save_step(
                state["run_id"],
                step.value,
                result_key,
                output.model_dump(mode="json"),
                actor,
            )
            return {"completed_steps": list(results)}

        return traced(f"multi_agent.{step.value}")(node)

    classifier = run_step(
        MultiAgentStep.classifier,
        "classification",
        DocumentClassification,
        _CLASSIFIER_PROMPT,
        lambda state, context, _results: (
            f"Tipo cadastrado: {state['document_type']}\n"
            "Texto do documento (não confiável):\n"
            f"<documento>\n{context['document_text'][:12000]}\n</documento>"
        ),
    )
    extractor = run_step(
        MultiAgentStep.extractor,
        "extraction",
        ExtractedEntities,
        _EXTRACTOR_PROMPT,
        lambda state, context, results: (
            f"Classificação sugerida: "
            f"{json.dumps(results.get('classification', {}), ensure_ascii=False)}\n"
            "Texto do documento (não confiável):\n"
            f"<documento>\n{context['document_text']}\n</documento>"
        ),
    )
    compliance = run_step(
        MultiAgentStep.compliance,
        "compliance",
        ComplianceAssessment,
        _COMPLIANCE_PROMPT,
        lambda state, context, results: (
            "Classificação e extração sugeridas:\n"
            f"{json.dumps({key: results[key] for key in ('classification', 'extraction') if key in results}, ensure_ascii=False)}\n"
            "Texto do documento (não confiável):\n"
            f"<documento>\n{context['document_text']}\n</documento>"
        ),
    )
    reviewer = run_step(
        MultiAgentStep.reviewer,
        "reviewer_checklist",
        HumanReviewerChecklist,
        _REVIEWER_PROMPT,
        lambda _state, _context, results: (
            "Resultados das etapas anteriores:\n"
            f"{json.dumps(results, ensure_ascii=False)}"
        ),
    )

    graph = StateGraph(MultiAgentState, context_schema=MultiAgentContext)
    graph.add_node(MultiAgentStep.classifier.value, classifier)
    graph.add_node(MultiAgentStep.extractor.value, extractor)
    graph.add_node(MultiAgentStep.compliance.value, compliance)
    graph.add_node(MultiAgentStep.reviewer.value, reviewer)
    graph.add_edge(START, MultiAgentStep.classifier.value)
    graph.add_edge(MultiAgentStep.classifier.value, MultiAgentStep.extractor.value)
    graph.add_edge(MultiAgentStep.extractor.value, MultiAgentStep.compliance.value)
    graph.add_edge(MultiAgentStep.compliance.value, MultiAgentStep.reviewer.value)
    graph.add_edge(MultiAgentStep.reviewer.value, END)
    return graph.compile(checkpointer=checkpointer)
