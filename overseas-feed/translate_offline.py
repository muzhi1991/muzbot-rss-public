"""Run the pinned Argos English-to-Chinese model without sending text to an API."""
from __future__ import annotations

import re
from pathlib import Path


_TECH_TERMS = re.compile(
    r"\b(?:Unreal Engine|Claude Code|OpenAI|GitHub Copilot|GitHub Actions|Hugging Face|"
    r"ChatGPT|Qwen|DeepSeek|Gemini CLI)\b|\$\d[\d,.]*[BMTKbmtk]?\b",
    re.IGNORECASE,
)


def _protect_terms(text: str) -> tuple[str, dict[str, str]]:
    terms = {}
    def protect(match: re.Match) -> str:
        marker = f"RSSGLOSS{len(terms)}Q"
        while marker in text:
            marker += "Q"
        terms[marker] = match.group()
        return marker
    return _TECH_TERMS.sub(protect, text), terms


def _restore_terms(text: str, terms: dict[str, str]) -> str | None:
    for marker, term in terms.items():
        if text.count(marker) != 1:
            return None
        text = text.replace(marker, term)
    return text


class ArgosEnglishChinese:
    def __init__(self, root: Path):
        import ctranslate2
        import sentencepiece
        from opencc import OpenCC

        self.tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(root / "sentencepiece.model"))
        self.model = ctranslate2.Translator(str(root / "model"), device="cpu",
                                           compute_type="int8", intra_threads=2)
        self.simplified = OpenCC("t2s")

    def __call__(self, text: str) -> str | None:
        protected, terms = _protect_terms(text[:450])
        pieces = self.tokenizer.encode(protected, out_type=str)
        result = self.model.translate_batch([pieces], beam_size=3, length_penalty=0.2,
                                            replace_unknowns=True, max_decoding_length=192)
        translated = self.tokenizer.decode(result[0].hypotheses[0]).replace("▁", " ")
        translated = _restore_terms(" ".join(translated.split()), terms)
        return self.simplified.convert(translated) if translated else None
