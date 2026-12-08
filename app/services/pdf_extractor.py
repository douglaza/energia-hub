from dataclasses import dataclass
from io import BytesIO

import fitz
from PIL import Image
import pytesseract

from app.services.observability import trace_span, traced


@dataclass(frozen=True)
class ExtractedPdfPage:
    page_number: int
    text: str


@dataclass(frozen=True)
class ExtractedPdfText:
    text: str
    extraction_method: str
    ocr_pages: list[int]
    pages: list[ExtractedPdfPage]


class PdfExtractionError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 422,
        extraction_method: str = "pymupdf",
        ocr_pages: list[int] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extraction_method = extraction_method
        self.ocr_pages = ocr_pages or []


class PdfTextExtractor:
    def __init__(
        self,
        max_pages: int,
        max_text_characters: int,
        ocr_languages: str,
        ocr_page_timeout_seconds: int,
    ):
        self.max_pages = max_pages
        self.max_text_characters = max_text_characters
        self.ocr_languages = ocr_languages
        self.ocr_page_timeout_seconds = ocr_page_timeout_seconds

    @traced("pdf.extraction")
    def extract(self, content: bytes) -> ExtractedPdfText:
        try:
            document = fitz.open(stream=content, filetype="pdf")
        except (fitz.FileDataError, fitz.EmptyFileError) as exc:
            raise PdfExtractionError(
                "invalid_pdf",
                "O arquivo não é um PDF que possa ser processado.",
            ) from exc

        with document:
            if document.needs_pass:
                raise PdfExtractionError(
                    "encrypted_pdf",
                    "PDFs protegidos por senha não podem ser analisados.",
                )
            if document.page_count > self.max_pages:
                raise PdfExtractionError(
                    "page_limit_exceeded",
                    f"O PDF excede o limite de {self.max_pages} páginas.",
                    status_code=413,
                )

            page_texts: list[str] = []
            extracted_pages: list[ExtractedPdfPage] = []
            ocr_pages: list[int] = []
            character_count = 0
            for page_number, page in enumerate(document, start=1):
                try:
                    text = page.get_text("text").strip()
                except RuntimeError as exc:
                    raise PdfExtractionError(
                        "pdf_read_failed",
                        "Não foi possível ler uma das páginas do PDF.",
                        ocr_pages=ocr_pages,
                    ) from exc

                if len(text) < 20:
                    ocr_pages.append(page_number)
                    try:
                        pixmap = page.get_pixmap(dpi=200, alpha=False)
                        image = Image.open(BytesIO(pixmap.tobytes("png")))
                        with trace_span("pdf.ocr") as span:
                            span.set_attribute("pdf.page_number", page_number)
                            text = pytesseract.image_to_string(
                                image,
                                lang=self.ocr_languages,
                                timeout=self.ocr_page_timeout_seconds,
                            ).strip()
                    except pytesseract.TesseractNotFoundError as exc:
                        raise PdfExtractionError(
                            "ocr_unavailable",
                            "Tesseract não está instalado ou não está disponível no PATH.",
                            status_code=503,
                            extraction_method="pymupdf+tesseract",
                            ocr_pages=ocr_pages,
                        ) from exc
                    except (pytesseract.TesseractError, RuntimeError, OSError) as exc:
                        raise PdfExtractionError(
                            "ocr_failed",
                            f"O OCR falhou na página {page_number}.",
                            status_code=503,
                            extraction_method="pymupdf+tesseract",
                            ocr_pages=ocr_pages,
                        ) from exc
                separator_length = 2 if text and character_count else 0
                if character_count + separator_length + len(text) > self.max_text_characters:
                    extraction_method = "pymupdf+tesseract" if ocr_pages else "pymupdf"
                    raise PdfExtractionError(
                        "text_limit_exceeded",
                        f"O texto extraído excede o limite de {self.max_text_characters} caracteres.",
                        status_code=413,
                        extraction_method=extraction_method,
                        ocr_pages=ocr_pages,
                    )
                page_texts.append(text)
                extracted_pages.append(ExtractedPdfPage(page_number, text))
                character_count += separator_length + len(text)

            extracted_text = "\n\n".join(text for text in page_texts if text).strip()
            extraction_method = "pymupdf+tesseract" if ocr_pages else "pymupdf"
            if not extracted_text:
                raise PdfExtractionError(
                    "empty_extraction",
                    "Não foi possível extrair texto do PDF.",
                    extraction_method=extraction_method,
                    ocr_pages=ocr_pages,
                )
            return ExtractedPdfText(
                extracted_text,
                extraction_method,
                ocr_pages,
                extracted_pages,
            )
