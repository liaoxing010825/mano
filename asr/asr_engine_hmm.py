"""On-device ASR engine — Qwen3-ASR-0.6B precompiled .hmm on the Houmo M50.

This is the hmm-backend counterpart to the funasr/Mano-ASR path in asr_daemon.py.
It runs the precompiled encode/prefill/decode .hmm triple on the compute stick
(device 0) via tcim_lite, sharing the device with the 35B daemon (verified
coexistent). Memory cost is device DDR (~1.5G), not host RAM.

The inference logic (encode loop -> prefill with audio-embed scatter -> greedy
decode) is lifted verbatim from Houmo's stock demo_asr.py, with the one fix the
M50 needs: the device must be opened with the HAL backend (Xh2HalBackend) exactly
like the 35B daemon, not the demo's default Xh1HdiBackend (which can't find its
driver lib on M50). See service-35b/scratch/asr_demo_hal.py for the validated
reference and the 35B daemon's infer/engine.py for the matching backend config.

Requires the qwen_asr package (Qwen3ASRProcessor), tcim_lite, torch, librosa.
These live in the Python312 runtime, NOT the agent's torch venv — the daemon is
spawned with config.ASR_HMM_PYTHON.
"""
import os
import re

import numpy as np
import librosa
import tcim_lite as tcim
import torch
from transformers import AutoConfig
from qwen_asr.core.transformers_backend import Qwen3ASRProcessor

# M50 (xh2) runs the HAL backend. Set before any device op so the WeightManager /
# load calls below resolve the right backend (mirrors infer/engine.py of the 35B
# daemon). setdefault so an explicit override from the spawner still wins.
os.environ.setdefault("HOUMO_TARGET", "xh2")
os.environ.setdefault("TCIM_BACKEND", "Xh2HalBackend")
os.environ.setdefault("HDPL_PLATFORM", "ASIC")

# The decoder emits "<asr_text>...the transcript...". Everything after the marker
# is the result.
_ASR_TEXT_PATTERN = re.compile(r"(?<=<asr_text>)[\s\S]*")

# Keep only CJK / latin / digits / common punctuation in the final text (drops
# stray control or special tokens the LM may emit).
_PUNCTUATION_CHARS = set(
    "，。！？；：" "''（）【】《》、·…—" ",.!?;:\"'()[]<>-" " "
)


def _is_valid_char(cp: int) -> bool:
    if (
        (0x4E00 <= cp <= 0x9FFF)
        or (0x3400 <= cp <= 0x4DBF)
        or (0x20000 <= cp <= 0x2A6DF)
        or (0x2A700 <= cp <= 0x2B73F)
        or (0x2B740 <= cp <= 0x2B81F)
        or (0x2B820 <= cp <= 0x2CEAF)
        or (0xF900 <= cp <= 0xFAFF)
        or (0x2F800 <= cp <= 0x2FA1F)
    ):
        return True
    if (0x0041 <= cp <= 0x005A) or (0x0061 <= cp <= 0x007A):
        return True
    if 0x0030 <= cp <= 0x0039:
        return True
    return chr(cp) in _PUNCTUATION_CHARS


def _filter_valid_chars(text: str) -> str:
    return "".join(c for c in text if _is_valid_char(ord(c)))


class AsrEngine:
    """Loads the precompiled Qwen3-ASR .hmm triple once; transcribe() per request.

    model_dir     directory holding qwen3_asr_{encode,prefill,decode}.hmm and
                  hmquant/quant_embedding.pt (the 1chip_2cores hmm dir).
    processor_dir Qwen3-ASR-0.6B processor (tokenizer + config, no weights).
    """

    def __init__(self, model_dir: str, processor_dir: str):
        self.device = torch.device("cpu")
        encode_path = os.path.join(model_dir, "qwen3_asr_encode.hmm")
        prefill_path = os.path.join(model_dir, "qwen3_asr_prefill.hmm")
        decode_path = os.path.join(model_dir, "qwen3_asr_decode.hmm")
        embedding_path = os.path.join(model_dir, "hmquant", "quant_embedding.pt")

        # Open device 0 with the HAL backend, same as the 35B daemon, so both
        # models share the stick. WeightManager(0) would pick the default
        # Xh1HdiBackend and fail on M50.
        dev_manager = tcim.runtime.DevManager([0], "Xh2HalBackend")
        weight_manager = tcim.runtime.WeightManager(dev_manager)

        self.encode = tcim.runtime.load(encode_path, option=tcim.runtime.Option(weight_manager))
        self.prefill = tcim.runtime.load(prefill_path, option=tcim.runtime.Option(weight_manager))

        decode_opt = tcim.runtime.Option(weight_manager)
        self.nblocks = self._get_nblocks()
        dummy_tensor_names = [
            f"model_layers_{i}_self_attn_kcache_input" for i in range(self.nblocks)
        ] + [
            f"model_layers_{i}_self_attn_vcache_input" for i in range(self.nblocks)
        ]
        decode_opt.set_dummy_tensors(dummy_tensor_names)
        self.decode = tcim.runtime.load(decode_path, option=decode_opt)

        self.max_new_tokens = self.prefill.get_input_info(
            self.prefill.get_input_name(3)
        ).shape[2]
        self.max_prefill = self.prefill.get_input_info(
            self.prefill.get_input_name(0)
        ).shape[1]

        self.processor = Qwen3ASRProcessor.from_pretrained(
            processor_dir, fix_mistral_regex=True
        )
        self.tokenizer = self.processor.tokenizer
        self.config = AutoConfig.from_pretrained(processor_dir, trust_remote_code=True)
        self.hidden_size = self.config.thinker_config.text_config.hidden_size

        if "<|audio_pad|>" in self.tokenizer.get_vocab():
            self.audio_pad_id = self.tokenizer.convert_tokens_to_ids("<|audio_pad|>")
        else:
            self.audio_pad_id = self.tokenizer.encode(
                "<|audio_pad|>", add_special_tokens=False
            )[0]

        # Host-side embedding lookup table (the .hmm runs on embeddings, not ids).
        embedding_tensor = torch.load(embedding_path, map_location=self.device)
        if os.environ.get("HOUMO_TARGET") == "xh2":
            embedding_tensor = embedding_tensor["weight"]
        if embedding_tensor.dtype != torch.float16:
            embedding_tensor = embedding_tensor.to(torch.float16)
        self.embedding_weight = np.ascontiguousarray(embedding_tensor.cpu().numpy())

        # Reusable hot-path buffers.
        self.prefill_embeds = np.zeros(
            (1, self.max_prefill, self.hidden_size), dtype=np.float16
        )
        self.prefill_valid_length_np = np.array([0], dtype=np.int32)
        self.prefill_current_length_np = np.array([0], dtype=np.int32)
        self.decode_valid_length_np = np.array([0], dtype=np.int32)
        self.decode_current_length_np = np.array([1], dtype=np.int32)

        # Link the prefill KV caches into decode so decode continues from prefill.
        for i in range(3, 2 * self.nblocks + 3):
            cache = self.prefill.get_input(self.prefill.get_input_name(i))
            self.decode.set_input(self.decode.get_input_name(i), cache)

        self.max_feature_one_loop = self.encode.get_input_info(
            self.encode.get_input_name(0)
        ).shape[2]

    # ---- device model topology helpers -----------------------------------
    def _get_nblocks(self) -> int:
        names = [
            self.prefill.get_input_name(i)
            for i in range(self.prefill.get_num_inputs())
        ]
        pat = re.compile(r"^model_layers_(\d+)_self_attn_kcache_input$")
        return sum(1 for n in names if pat.match(n))

    def _feat_extract_output_lengths(self, input_lengths: int) -> int:
        leave = input_lengths % 100
        feat = (leave - 1) // 2 + 1
        return int(((feat - 1) // 2 + 1 - 1) // 2 + 1 + (input_lengths // 100) * 13)

    # ---- the three device stages -----------------------------------------
    def _run_encode(self, input_features):
        feats = input_features.float().numpy()
        origin_len = feats.shape[2]
        feats = np.pad(
            feats,
            ((0, 0), (0, 0), (0, self.max_feature_one_loop - origin_len)),
            mode="constant",
            constant_values=0.0,
        )
        self.encode.set_input(self.encode.get_input_name(0), feats)
        self.encode.set_input(
            self.encode.get_input_name(1), np.array([origin_len], dtype=np.int32)
        )
        self.encode.run()
        self.encode.sync()
        out = self.encode.get_output(self.encode.get_output_name(0))
        if hasattr(out, "numpy"):
            out = out.numpy()
        return out, origin_len

    def _run_prefill(self, origin_feature_lens, input_ids, audio_embeds):
        t_out = self._feat_extract_output_lengths(origin_feature_lens)
        audio_embeds = audio_embeds[:, :t_out, :]
        if audio_embeds.ndim == 2:
            audio_embeds = audio_embeds[np.newaxis, :, :]
        if audio_embeds.dtype != np.float16:
            audio_embeds = audio_embeds.astype(np.float16, copy=False)

        text_ids = input_ids.cpu().numpy()
        text_embeds = self.embedding_weight[text_ids]

        embeds = self.prefill_embeds
        embeds.fill(0)
        pad_indices = np.where(text_ids == self.audio_pad_id)[1]
        if len(pad_indices) > 0:
            start_idx, end_idx = int(pad_indices[0]), int(pad_indices[-1])
            cursor = 0
            left_len = min(start_idx, self.max_prefill)
            if left_len > 0:
                embeds[:, :left_len, :] = text_embeds[:, :left_len, :]
                cursor += left_len
            remain = self.max_prefill - cursor
            if remain > 0:
                audio_len = min(audio_embeds.shape[1], remain)
                if audio_len > 0:
                    embeds[:, cursor : cursor + audio_len, :] = audio_embeds[:, :audio_len, :]
                    cursor += audio_len
            remain = self.max_prefill - cursor
            if remain > 0:
                tail_start = end_idx + 1
                tail_avail = max(text_embeds.shape[1] - tail_start, 0)
                tail_len = min(tail_avail, remain)
                if tail_len > 0:
                    embeds[:, cursor : cursor + tail_len, :] = text_embeds[
                        :, tail_start : tail_start + tail_len, :
                    ]
                    cursor += tail_len
            length = cursor
        else:
            length = min(text_embeds.shape[1], self.max_prefill)
            if length > 0:
                embeds[:, :length, :] = text_embeds[:, :length, :]

        self.prefill_current_length_np[0] = length
        self.prefill.set_input(self.prefill.get_input_name(0), embeds)
        self.prefill.set_input(self.prefill.get_input_name(1), self.prefill_valid_length_np)
        self.prefill.set_input(self.prefill.get_input_name(2), self.prefill_current_length_np)
        self.prefill.run()
        self.prefill.sync()
        last_hidden = self.prefill.get_output(self.prefill.get_output_name(0))
        if hasattr(last_hidden, "numpy"):
            last_hidden = last_hidden.numpy()
        return last_hidden, length

    def _run_decode(self, next_token_id, length) -> list:
        self.decode_valid_length_np[0] = length
        valid_length_np = self.decode_valid_length_np
        current_length_np = self.decode_current_length_np
        generated_ids = [next_token_id]
        eos_token_id = self.tokenizer.eos_token_id

        for _ in range(self.max_new_tokens):
            token_id = generated_ids[-1]
            next_embed = self.embedding_weight[token_id : token_id + 1, :].reshape(1, 1, -1)
            self.decode.set_input(self.decode.get_input_name(0), next_embed)
            self.decode.set_input(self.decode.get_input_name(1), valid_length_np)
            self.decode.set_input(self.decode.get_input_name(2), current_length_np)
            self.decode.run()
            self.decode.sync()
            out = self.decode.get_output(self.decode.get_output_name(0))
            if hasattr(out, "numpy"):
                out = out.numpy()
            next_id = int(np.argmax(out, axis=-1).item())
            generated_ids.append(next_id)
            valid_length_np[0] += 1
            if next_id == eos_token_id:
                break
        return generated_ids

    # ---- public API -------------------------------------------------------
    def transcribe(self, audio_path: str, lang: str = "中文") -> str:
        """Transcribe an audio file (any format librosa/ffmpeg can read) to text."""
        sample, orig_sr = librosa.load(audio_path, sr=None, mono=True)
        audio = (
            librosa.resample(sample, orig_sr=orig_sr, target_sr=16000)
            if orig_sr != 16000
            else sample
        )

        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": [{"type": "audio", "audio": "placeholder"}]},
        ]
        prompt = self.processor.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=False
        )
        all_inputs = self.processor(
            text=prompt, audio=audio, return_tensors="pt", padding=True
        ).to(self.device)

        features = all_inputs["input_features"]
        input_ids = all_inputs["input_ids"]
        total_len = features.shape[2]
        loop_count = (total_len // self.max_feature_one_loop) + 1

        generated_ids: list = []
        for loop_idx in range(loop_count):
            start = loop_idx * self.max_feature_one_loop
            end = min(start + self.max_feature_one_loop, total_len)
            audio_embeds, origin_len = self._run_encode(features[:, :, start:end])
            last_hidden, length = self._run_prefill(origin_len, input_ids, audio_embeds)
            next_token_id = int(np.argmax(last_hidden, axis=-1).item())
            generated_ids = self._run_decode(next_token_id, length)

        full = self.tokenizer.decode(generated_ids, skip_special_tokens=True)
        match = _ASR_TEXT_PATTERN.search(full)
        text = match.group() if match else full
        return _filter_valid_chars(text).strip()
