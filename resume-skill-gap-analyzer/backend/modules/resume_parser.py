"""
=============================================================================
 Resume Parser Module
=============================================================================
 Role in the pipeline:
   This is the FIRST stage of the analysis pipeline. It takes in a resume
   file (PDF or TXT), extracts the raw text, and then identifies technical
   skills by matching against the master skills list.

 Techniques used:
   - PyMuPDF for PDF text extraction
   - spaCy NLP for noun-chunk and named-entity extraction
   - Regex word-boundary matching for precise skill detection
=============================================================================
"""

import re
import unicodedata
from typing import Dict, List, Tuple

import pymupdf
import spacy
from loguru import logger

from modules.ocr import read_scan


def normalize_pdf_text(text: str) -> str:
    """
    Normalize Unicode characters commonly found in PDF-extracted text.

    PDFs often contain special Unicode characters that break regex matching:
    - Non-breaking spaces (U+00A0) instead of regular spaces
    - En/em dashes instead of hyphens
    - Smart quotes instead of straight quotes
    - Ligatures (fi, fl, ff, ffi, ffl)
    - Zero-width characters
    - Various Unicode whitespace characters

    This normalization ensures skill-matching regex patterns can find skills
    even when the PDF uses non-standard characters.
    """
    # Replace Unicode dashes with regular hyphen
    text = text.replace('\u2010', '-')  # Hyphen
    text = text.replace('\u2011', '-')  # Non-breaking hyphen
    text = text.replace('\u2012', '-')  # Figure dash
    text = text.replace('\u2013', '-')  # En dash
    text = text.replace('\u2014', '-')  # Em dash
    text = text.replace('\u2015', '-')  # Horizontal bar
    text = text.replace('\u2212', '-')  # Minus sign
    text = text.replace('\uFE58', '-')  # Small em dash
    text = text.replace('\uFE63', '-')  # Small hyphen-minus
    text = text.replace('\uFF0D', '-')  # Fullwidth hyphen-minus

    # Replace Unicode whitespace with regular space
    text = text.replace('\u00A0', ' ')  # Non-breaking space
    text = text.replace('\u2000', ' ')  # En quad
    text = text.replace('\u2001', ' ')  # Em quad
    text = text.replace('\u2002', ' ')  # En space
    text = text.replace('\u2003', ' ')  # Em space
    text = text.replace('\u2004', ' ')  # Three-per-em space
    text = text.replace('\u2005', ' ')  # Four-per-em space
    text = text.replace('\u2006', ' ')  # Six-per-em space
    text = text.replace('\u2007', ' ')  # Figure space
    text = text.replace('\u2008', ' ')  # Punctuation space
    text = text.replace('\u2009', ' ')  # Thin space
    text = text.replace('\u200A', ' ')  # Hair space
    text = text.replace('\u202F', ' ')  # Narrow no-break space
    text = text.replace('\u205F', ' ')  # Medium mathematical space
    text = text.replace('\u3000', ' ')  # Ideographic space

    # Remove zero-width characters
    text = text.replace('\u200B', '')   # Zero-width space
    text = text.replace('\u200C', '')   # Zero-width non-joiner
    text = text.replace('\u200D', '')   # Zero-width joiner
    text = text.replace('\uFEFF', '')   # BOM / zero-width no-break space

    # Replace smart quotes with straight quotes
    text = text.replace('\u2018', "'")  # Left single quote
    text = text.replace('\u2019', "'")  # Right single quote
    text = text.replace('\u201C', '"')  # Left double quote
    text = text.replace('\u201D', '"')  # Right double quote

    # Replace common ligatures
    text = text.replace('\uFB00', 'ff')   # ff ligature
    text = text.replace('\uFB01', 'fi')   # fi ligature
    text = text.replace('\uFB02', 'fl')   # fl ligature
    text = text.replace('\uFB03', 'ffi')  # ffi ligature
    text = text.replace('\uFB04', 'ffl')  # ffl ligature

    # Replace fullwidth Latin letters with ASCII (common in some PDFs)
    text = text.replace('\uFF0B', '+')  # Fullwidth plus
    text = text.replace('\uFF03', '#')  # Fullwidth hash

    # Normalize remaining Unicode to NFKC form (decomposes compatibility chars)
    text = unicodedata.normalize('NFKC', text)

    # Collapse multiple spaces into one
    text = re.sub(r' {2,}', ' ', text)

    return text


# Skills that are also everyday words. These only count when written the way the
# skill is written, so "go to work" is not Go and "the rest of" is not REST.
CASE_SENSITIVE_TERMS = {
    "Go", "R", "Move", "Swift", "Rust", "Crystal", "Julia", "Assembly", "Shell", "Express",
    "Spring", "Remix", "Astro", "Gin", "Fiber", "Echo", "Rocket", "Ray", "Panel", "Bun",
    "Haystack", "Neptune", "Helm", "Consul", "Vault", "Packer", "Loki", "Sketch", "Notion",
    "Slack", "Prefect", "Cursor", "Excel", "Render", "Railway", "Neon", "Convex", "Oracle",
    "Spark", "LESS", "SOLID", "Transformer", "Flask", "Celery", "Node", "Nest", "Rails",
    "REST", "Unity", "Falco", "Drizzle", "Electron", "Cockroach",
}

_SPECIAL_PATTERNS = {
    # Not "Go to market", "Go-getter" or "Go through".
    "Go": r"(?<![\w-])Go(?![\w-])(?!\s+(?:to|through|for|on|ahead|live|above|beyond|the|into|with)\b)",
    # Not "R&D", and not a middle initial such as "John R. Smith".
    "R": r"(?<![\w&'.])R(?![\w&'])(?!\.\s*[A-Z][a-z])",
}


def _term_pattern(term: str) -> "re.Pattern":
    """Match a skill as a whole term, including ones like C++, F# and .NET."""
    if term in _SPECIAL_PATTERNS:
        return re.compile(_SPECIAL_PATTERNS[term])
    left = r"(?<!\w)" if re.match(r"\w", term) else ""
    right = r"(?!\w)" if re.search(r"\w$", term) else ""
    flags = 0 if term in CASE_SENSITIVE_TERMS else re.IGNORECASE
    return re.compile(left + re.escape(term) + right, flags)


def compile_skill_patterns(
    skills_master: Dict[str, List[str]],
    skill_aliases: Dict[str, str] = None,
) -> Dict[str, "re.Pattern"]:
    """
    Pre-compile regex patterns for all skills and aliases. Call once at startup.

    Alias keys start with "__alias__". Use find_skills() to search text: it turns
    those keys back into skill names. Search the original text, not a lowercased copy.
    """
    patterns = {
        skill: _term_pattern(skill)
        for skills in skills_master.values() for skill in skills
    }
    for alias in (skill_aliases or {}):
        patterns[f"__alias__{alias}"] = _term_pattern(alias)
    return patterns


def find_skills(text: str, skills_master: Dict[str, List[str]] = None) -> set:
    """Return the canonical names of all skills mentioned in the text."""
    patterns = get_compiled_patterns() or compile_skill_patterns(
        skills_master or {}, get_skill_aliases()
    )
    aliases = get_skill_aliases()
    found = set()
    for key, pattern in patterns.items():
        if pattern.search(text):
            if key.startswith("__alias__"):
                canonical = aliases.get(key[len("__alias__"):])
                if canonical:
                    found.add(canonical)
            else:
                found.add(key)
    return found


# Module-level alias mapping
_skill_aliases: Dict[str, str] = {}


def set_skill_aliases(aliases: Dict[str, str]) -> None:
    """Set the module-level alias mapping."""
    global _skill_aliases
    _skill_aliases = aliases


def get_skill_aliases() -> Dict[str, str]:
    """Get the module-level alias mapping."""
    return _skill_aliases


# Module-level cache for compiled patterns
_compiled_skill_patterns: Dict[str, "re.Pattern"] = {}


def set_compiled_patterns(patterns: Dict[str, "re.Pattern"]) -> None:
    """Set the module-level compiled patterns cache."""
    global _compiled_skill_patterns
    _compiled_skill_patterns = patterns


def get_compiled_patterns() -> Dict[str, "re.Pattern"]:
    """Get the module-level compiled patterns cache."""
    return _compiled_skill_patterns


# Module-level flattened skills list (computed once at startup)
_all_skills_flat: List[str] = []


def set_flat_skills(skills_master: Dict[str, List[str]]) -> None:
    """Flatten skills_master once at startup."""
    global _all_skills_flat
    _all_skills_flat = [skill for skills in skills_master.values() for skill in skills]


def get_flat_skills() -> List[str]:
    """Get the pre-flattened skills list."""
    return _all_skills_flat


_EMAIL_OR_LINK = re.compile(
    r"\S+@\S+|(?:https?://|www\.)\S+|\b[\w.-]+\.(?:com|in|io|org|net|dev|app|me|co)/\S*", re.IGNORECASE)
# Ten or more digits, so that "2023 - 2026" stays.
_PHONE_NUMBER = re.compile(r"\+?\(?\d(?:[ ().-]{0,3}\d){9,}")


def hide_contact_details(text: str) -> str:
    """Remove emails, links and phone numbers before text goes to an outside AI service."""
    return _PHONE_NUMBER.sub("[removed]", _EMAIL_OR_LINK.sub("[removed]", text))


IMAGE_TYPES = ("jpg", "jpeg", "png")
MIN_PDF_TEXT = 40  # a PDF with fewer characters than this is a scan
MAX_UNPACKED_DOCX = 100 * 1024 * 1024


class ResumeParser:
    """Parses resume files and extracts technical skills and personal info from the text."""

    # Regex patterns for extracting personal info
    EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
    PHONE_PATTERN = re.compile(
        # Indian mobiles are often written 98765 43210, the rest as 555 123 4567.
        r"(?:\+?91[\s\-]?)?\b[6-9]\d{4}[\s\-]\d{5}\b"
        r"|(?:\+?\d{1,3}[\s\-]?)?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{4}"
    )
    GITHUB_URL_PATTERN = re.compile(
        r"(?:https?://)?(?:www\.)?github\.com/([a-zA-Z0-9\-]+)", re.IGNORECASE
    )
    LINKEDIN_URL_PATTERN = re.compile(
        r"(?:https?://)?(?:www\.)?linkedin\.com/in/([a-zA-Z0-9\-]+)", re.IGNORECASE
    )
    EDUCATION_KEYWORDS = [
        "B.Tech", "B.E.", "B.Sc", "M.Tech", "M.E.", "M.Sc", "MBA", "Ph.D", "PhD",
        "Bachelor", "Master", "Diploma", "Associate", "B.S.", "M.S.", "B.A.", "M.A.",
        "Computer Science", "Information Technology", "Engineering",
        "University", "Institute", "College",
    ]

    def __init__(self) -> None:
        """Initialize the parser by loading the spaCy English NLP model."""
        try:
            self.nlp = spacy.load("en_core_web_sm")
            logger.info("[ResumeParser] spaCy model loaded successfully.")
        except OSError:
            logger.warning("[ResumeParser] spaCy model 'en_core_web_sm' not found. Run: python -m spacy download en_core_web_sm")
            self.nlp = None

    # -----------------------------------------------------------------
    #  PDF Text Extraction
    # -----------------------------------------------------------------
    def extract_text_from_pdf(self, file_bytes: bytes) -> str:
        """
        Extract raw text from a PDF file using PyMuPDF.

        Args:
            file_bytes: The raw bytes of the uploaded PDF file.

        Returns:
            A single string containing all text from every page.
        """
        text = ""
        try:
            # Open the PDF from an in-memory byte stream
            doc = pymupdf.open(stream=file_bytes, filetype="pdf")

            # Iterate through every page and accumulate text
            for page_num in range(len(doc)):
                page = doc.load_page(page_num)
                page_text = page.get_text()
                text += page_text + "\n"

            page_count = len(doc)
            doc.close()

            # Normalize Unicode chars (PDFs often have non-breaking spaces,
            # special dashes, ligatures etc. that break skill regex matching)
            text = normalize_pdf_text(text)
            logger.info(f"[ResumeParser] Extracted text from PDF ({page_count} pages).")

        except Exception as e:
            logger.error(f"[ResumeParser] Error extracting PDF text: {e}")
            text = ""

        return text.strip()

    # -----------------------------------------------------------------
    #  DOCX Text Extraction
    # -----------------------------------------------------------------
    def extract_text_from_docx(self, file_bytes: bytes) -> str:
        """Extract raw text from a DOCX file, including tables, in reading order."""
        import io
        import zipfile
        try:
            from docx import Document
            from docx.table import Table

            # A .docx is a zip, and a tiny one can unpack to gigabytes.
            with zipfile.ZipFile(io.BytesIO(file_bytes)) as archive:
                if sum(f.file_size for f in archive.infolist()) > MAX_UNPACKED_DOCX:
                    raise ValueError("the file unpacks to an unreasonable size")

            def read(container):
                for item in container.iter_inner_content():
                    if isinstance(item, Table):
                        seen = set()
                        for row in item.rows:
                            for cell in row.cells:
                                if cell._tc not in seen:  # merged cells repeat
                                    seen.add(cell._tc)
                                    yield from read(cell)
                    else:
                        yield item.text

            paragraphs = [text for text in read(Document(io.BytesIO(file_bytes))) if text.strip()]
            text = "\n".join(paragraphs)
            text = normalize_pdf_text(text)
            logger.info(f"[ResumeParser] Extracted text from DOCX ({len(paragraphs)} paragraphs).")
            return text.strip()
        except Exception as e:
            logger.error(f"[ResumeParser] Error extracting DOCX text: {e}")
            return ""

    # -----------------------------------------------------------------
    #  Plain Text Extraction
    # -----------------------------------------------------------------
    def extract_text_from_txt(self, file_bytes: bytes) -> str:
        """
        Decode plain-text resume content from raw bytes.

        Args:
            file_bytes: The raw bytes of the uploaded TXT file.

        Returns:
            The decoded text string.
        """
        try:
            # Try UTF-8 first, fall back to latin-1 for broader compatibility
            text = file_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = file_bytes.decode("latin-1")

        logger.info(f"[ResumeParser] Extracted text from TXT ({len(text)} characters).")
        return text.strip()

    # -----------------------------------------------------------------
    #  Skill Extraction (Core NLP + Regex Logic)
    # -----------------------------------------------------------------
    def extract_skills(self, text: str, skills_master: Dict[str, List[str]], spacy_doc=None) -> List[str]:
        """
        Identify technical skills mentioned in the resume text.

        Strategy:
          1. Flatten the skills_master dict into a single searchable list.
          2. Use regex word-boundary matching to find each skill in the text.
             This prevents partial matches (e.g., "R" inside "React").
          3. Use spaCy to extract noun chunks and named entities as
             supplementary signals for skill detection.
          4. Deduplicate and sort the final list alphabetically.

        Args:
            text:          The raw resume text (already extracted).
            skills_master: The master skills dictionary keyed by category.

        Returns:
            A sorted, deduplicated list of skill names found in the text.
        """
        found_skills = find_skills(text, skills_master)

        # Flatten for spaCy NLP matching below
        all_skills = []
        for category, skills in skills_master.items():
            all_skills.extend(skills)

        # --- spaCy NLP-based extraction (supplementary) ---
        if self.nlp is not None:
            doc = spacy_doc if spacy_doc is not None else self.nlp(text)

            # Extract noun chunks (e.g., "machine learning", "data science")
            noun_chunks = [chunk.text.lower().strip() for chunk in doc.noun_chunks]

            # Extract named entities (e.g., "Python", "AWS")
            entities = [ent.text.lower().strip() for ent in doc.ents]

            # Check if any master skill appears in noun chunks or entities
            for skill in all_skills:
                if skill in CASE_SENSITIVE_TERMS:
                    continue
                skill_lower = skill.lower()
                if skill_lower in noun_chunks or skill_lower in entities:
                    found_skills.add(skill)

        # Sort alphabetically for consistent output
        result = sorted(found_skills)
        logger.info(f"[ResumeParser] Found {len(result)} skills in resume text.")
        return result

    # -----------------------------------------------------------------
    #  Personal Info Extraction
    # -----------------------------------------------------------------
    def extract_personal_info(self, text: str, spacy_doc=None) -> Dict:
        """
        Extract personal information from resume text.
        Returns dict with: name, email, phone, github_username, github_url,
                           linkedin_url, education
        """
        info: Dict = {
            "name": "",
            "email": "",
            "phone": "",
            "github_username": "",
            "github_url": "",
            "linkedin_url": "",
            "education": "",
        }

        # Email
        email_match = self.EMAIL_PATTERN.search(text)
        if email_match:
            info["email"] = email_match.group(0)

        # Phone
        phone_match = self.PHONE_PATTERN.search(text)
        if phone_match:
            info["phone"] = phone_match.group(0).strip()

        # GitHub URL and username
        github_match = self.GITHUB_URL_PATTERN.search(text)
        if github_match:
            info["github_username"] = github_match.group(1)
            info["github_url"] = github_match.group(0)
            if not info["github_url"].startswith("http"):
                info["github_url"] = "https://" + info["github_url"]

        # LinkedIn URL
        linkedin_match = self.LINKEDIN_URL_PATTERN.search(text)
        if linkedin_match:
            info["linkedin_url"] = linkedin_match.group(0)
            if not info["linkedin_url"].startswith("http"):
                info["linkedin_url"] = "https://" + info["linkedin_url"]

        # --- Name Extraction ---
        # Strategy: try first-line heuristic first (most reliable for standard resumes),
        # then validate/supplement with spaCy NER.

        # Blacklist: words that spaCy commonly misidentifies as PERSON
        _name_blacklist = {
            "algorithm", "algorithms", "summary", "objective", "education",
            "experience", "skills", "projects", "references", "professional",
            "technical", "curriculum", "vitae", "resume", "data", "engineering",
            "computer", "science", "information", "technology", "university",
            "institute", "college", "bachelor", "master", "work", "career",
            "contact", "personal", "about", "overview", "profile", "introduction",
        }

        # First: try the first-line heuristic (most resumes put the name on line 1)
        lines = [l.strip() for l in text.split("\n") if l.strip()]
        first_line_candidate = ""
        if lines:
            first_line = lines[0]
            # First line is often the name if it's short, has no special chars,
            # and doesn't look like a section header or technical term
            fl_lower = first_line.lower()
            if (
                len(first_line) < 50
                and not self.EMAIL_PATTERN.search(first_line)
                and not self.PHONE_PATTERN.search(first_line)
                and not any(kw in fl_lower for kw in _name_blacklist)
                # Name should have at least 2 words (first + last)
                and len(first_line.split()) >= 2
                # All words should be alphabetic (names don't contain special chars)
                and all(word.isalpha() for word in first_line.replace("-", "").replace(".", "").split())
            ):
                first_line_candidate = first_line

        # Second: use spaCy NER to find PERSON entities as validation/fallback
        spacy_name_candidate = ""
        if self.nlp is not None:
            if spacy_doc is not None:
                doc = spacy_doc
            else:
                doc = self.nlp(text[:500])
            for ent in doc.ents:
                if ent.start_char > 500:
                    break
                if ent.label_ == "PERSON":
                    # Clean up: spaCy may span multiple lines — take only the name-like parts
                    raw_name = ent.text.strip()
                    # If it spans newlines, take the part that looks like a name
                    name_parts = [p.strip() for p in raw_name.split("\n") if p.strip()]
                    name = ""
                    for part in name_parts:
                        part_lower = part.lower()
                        if (
                            len(part) > 2
                            and not any(c.isdigit() for c in part)
                            and not any(word in _name_blacklist for word in part_lower.split())
                            and part.replace("-", "").replace(".", "").replace(" ", "").isalpha()
                        ):
                            name = part
                            break
                    if name and len(name.split()) >= 2:
                        spacy_name_candidate = name
                        break

        # Decide: prefer first-line if valid, else spaCy, else single-word first-line
        if first_line_candidate:
            info["name"] = first_line_candidate
        elif spacy_name_candidate:
            info["name"] = spacy_name_candidate
        elif lines:
            # Last resort: first line if it's short and looks like a name (even single word)
            first_line = lines[0]
            fl_lower = first_line.lower()
            if (
                len(first_line) < 40
                and first_line.replace("-", "").replace(".", "").replace(" ", "").isalpha()
                and not self.EMAIL_PATTERN.search(first_line)
                and fl_lower not in _name_blacklist
                and not any(kw in fl_lower for kw in _name_blacklist)
            ):
                info["name"] = first_line

        # Education — find lines containing education keywords
        # (under the Education heading if there is one, so jobs such as
        # "Software Engineering Intern" are not mistaken for a degree).
        education_lines = []
        heading = re.search(r"^\W*(?:education|academic)[^\n]{0,30}$", text, re.IGNORECASE | re.MULTILINE)
        for line in text[heading.end() if heading else 0:].split("\n"):
            line_stripped = line.strip()
            if any(kw.lower() in line_stripped.lower() for kw in self.EDUCATION_KEYWORDS):
                if len(line_stripped) > 5 and len(line_stripped) < 200:
                    education_lines.append(line_stripped)
        if education_lines:
            info["education"] = " | ".join(education_lines[:3])

        return info

    def read_file(self, file_bytes: bytes, filename: str) -> Tuple[str, bool]:
        """
        Get the text out of a resume. Returns (text, scanned), where `scanned` means it
        was read from a picture and may contain mistakes. Raises ValueError when there
        is nothing to read.
        """
        extension = filename.lower().rpartition(".")[2]
        readers = {
            "pdf": self.extract_text_from_pdf,
            "docx": self.extract_text_from_docx,
            "txt": self.extract_text_from_txt,
        }
        if extension not in readers and extension not in IMAGE_TYPES:
            raise ValueError(f"'{filename}' is not a PDF, Word (.docx), text or image file.")

        text, scanned = "", False
        if extension in readers:
            text = readers[extension](file_bytes)
        if extension in IMAGE_TYPES or (extension == "pdf" and len(text.strip()) < MIN_PDF_TEXT):
            # Bullet points often come out as a stray symbol, or as the letter e or o.
            found = re.sub(r"(?m)^[ \t]*(?:[^\w\s(+]|[eo](?=\s+[A-Z]))[ \t]+", "• ",
                           normalize_pdf_text(read_scan(file_bytes, extension)))
            if len(found.strip()) > len(text.strip()):
                text, scanned = found, True

        # Null and broken characters can't be stored or shown.
        text = text.replace("\x00", "").encode("utf-8", "ignore").decode()
        if not text.strip():
            logger.warning("[ResumeParser] No text extracted from file.")
            raise ValueError(f"We could not find any text in '{filename}'. It may be damaged, or too blurry to read.")
        return text, scanned

    def read_text(self, file_bytes: bytes, filename: str) -> str:
        return self.read_file(file_bytes, filename)[0]

    # -----------------------------------------------------------------
    #  Main Parse Method (Entry Point)
    # -----------------------------------------------------------------
    def parse(
        self,
        file_bytes: bytes,
        filename: str,
        skills_master: Dict[str, List[str]],
    ) -> Dict:
        """
        Parse a resume file and extract skills — main entry point.

        Routes to the correct text extractor based on file extension,
        then runs skill extraction on the resulting text.

        Args:
            file_bytes:    Raw bytes of the uploaded file.
            filename:      Original filename (used to determine file type).
            skills_master: The master skills dictionary.

        Returns:
            A dict containing:
              - raw_text:         The full extracted text
              - extracted_skills: List of identified skill names
              - skill_count:      Number of skills found
        """
        logger.info(f"[ResumeParser] Parsing file: {filename}")

        raw_text = self.read_text(file_bytes, filename)

        # Run spaCy NLP once and share the doc across both extraction methods
        spacy_doc = self.nlp(raw_text) if self.nlp else None

        # Run skill extraction on the raw text (reuse spaCy doc)
        extracted_skills = self.extract_skills(raw_text, skills_master, spacy_doc=spacy_doc)

        # Extract personal info (reuse spaCy doc — filters entities by position)
        personal_info = self.extract_personal_info(raw_text, spacy_doc=spacy_doc)

        return {
            "raw_text": raw_text,
            "extracted_skills": extracted_skills,
            "skill_count": len(extracted_skills),
            "personal_info": personal_info,
        }
