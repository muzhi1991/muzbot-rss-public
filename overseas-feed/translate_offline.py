"""Run the pinned Argos English-to-Chinese model without sending text to an API."""
from __future__ import annotations

from pathlib import Path


class ArgosEnglishChinese:
    def __init__(self, root: Path):
        import ctranslate2
        import sentencepiece
        from opencc import OpenCC

        self.tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(root / "sentencepiece.model"))
        self.model = ctranslate2.Translator(str(root / "model"), device="cpu",
                                           compute_type="int8", intra_threads=2)
        self.simplified = OpenCC("t2s")

    def __call__(self, text: str) -> str:
        pieces = self.tokenizer.encode(text[:450], out_type=str)
        result = self.model.translate_batch([pieces], beam_size=3, length_penalty=0.2,
                                            replace_unknowns=True, max_decoding_length=192)
        translated = self.tokenizer.decode(result[0].hypotheses[0]).replace("▁", " ")
        return self.simplified.convert(" ".join(translated.split()))
