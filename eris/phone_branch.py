"""
phone_branch.py — Pasketti phonological error detection, extracted from notebook cells.

The main entry point is run_pasketti_eris(), which runs Pasketti's WavLM-CTC model to:
  1. Get frame-level phone logits
  2. Force-align expected phones (from eSpeak) to the audio
  3. Score every aligned phone: expected-phone probability AND model's top prediction
  4. Classify through pasketti_classifier to separate genuine errors from notation artifacts

This is the "how it was said" branch — phonological substitutions/omissions inside words.
Combine with the word-level ASR branch (pipeline.py) to get the full picture.
"""
import time
import json
from pathlib import Path
import numpy as np
from scipy.special import log_softmax

from eris import utils as eris_fixes
from eris import classifier as pc
from eris.assessment_config import flap_tolerance_enabled


def run_pasketti_eris(audio_16k, reference_text, recording_id, *, 
                       model, processor, vocab, id_to_token, blank_id, device,
                       save_report=True, verbose=True, output_dir=None, reference_is_raw_phones=False):
    """
    Run Pasketti phoneme recognition and error classification on a single audio segment.
    
    Parameters:
        audio_16k: float32 mono numpy array at 16kHz
        reference_text: the text the child was expected to read (or raw IPA phone string if reference_is_raw_phones=True)
        recording_id: identifier for this recording/segment
        model: WavLMForCTC model instance (already on device, in eval mode)
        processor: Wav2Vec2Processor instance
        vocab: dict mapping phone -> token_id
        id_to_token: dict mapping token_id -> phone
        blank_id: token id for CTC blank
        device: torch device
        save_report: whether to write JSON report to disk
        verbose: whether to print summary
        output_dir: where to save reports (default: cwd/eris_output)
        reference_is_raw_phones: if True, treat reference_text as a literal phone string to align against,
                                 skipping eSpeak phonemization (for letter-sound tasks)
    
    Returns:
        dict with schema_version, recording, config, phone_events, candidate_errors, summary
    """
    import torch
    
    if output_dir is None:
        output_dir = Path.cwd() / 'eris_output'
    else:
        output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    duration = len(audio_16k) / 16000

    # vocab's keys are Pasketti's NATIVE token strings (e.g. "ɹ"), but expected phones coming
    # out of espeak_word_phones()/refine_reference_phones() are already canonicalized (e.g. "r")
    # via canon_phones. Looking those up directly in `vocab` finds nothing and silently drops
    # the phone before alignment ever runs. Build one canonical -> token_id map, once, and use
    # it for every expected-phone lookup instead of raw `vocab`.
    canon_to_tid = {}
    for tok, tid in vocab.items():
        c = pc.canon_single(tok)
        canon_to_tid.setdefault(c, tid)

    # --- Pasketti forward pass -> frame-level logits
    t0 = time.perf_counter()
    with torch.inference_mode():
        inputs = processor(audio_16k, sampling_rate=16000, return_tensors='pt').input_values.to(device)
        logits = model(inputs).logits[0].cpu().numpy().astype(np.float64)   # (T, V)
    infer_s = time.perf_counter() - t0
    T, V = logits.shape
    frame_seconds = duration / T
    log_probs = log_softmax(logits, axis=-1)
    probs = np.exp(log_probs)
    heard = pc.heard_phones(logits.argmax(axis=-1), id_to_token, blank_id)

    # --- expected phones from eSpeak, canonicalised, with a flat token-id target list
    ref_words = [w.strip('.,!?\u201c\u201d"\'') for w in reference_text.split()]
    ref_words = [w for w in ref_words if w]
    word_phone_rows, flat_targets, flat_word_index = [], [], []
    for wi, w in enumerate(ref_words):
        if reference_is_raw_phones:
            phones = pc.raw_reference_phones(w)   # 1C: the letter sound itself, not eSpeak's letter name
        else:
            phones = eris_fixes.espeak_word_phones(w)
            phones = pc.refine_reference_phones(phones)   # affricate / r-coloured-schwa merge, ɜ/a -> vocab symbols
        word_phone_rows.append({'word': w, 'word_index': wi, 'phones': phones})
        for p in phones:
            tid = canon_to_tid.get(p)
            if tid is None:
                continue
            flat_targets.append(tid)
            flat_word_index.append(wi)
    missing = sorted({p for row in word_phone_rows for p in row['phones'] if p not in canon_to_tid})

    if not flat_targets:
        raise ValueError(f'{recording_id}: no expected phones survived vocab filtering; check reference_text.')
    if T < len(flat_targets):
        raise ValueError(f'{recording_id}: audio too short ({T} frames) for {len(flat_targets)} expected phones.')

    # --- forced alignment (numpy CTC Viterbi)
    spans = eris_fixes.ctc_force_align(log_probs, flat_targets, blank=blank_id)

    # --- score every aligned phone: expected-phone prob AND the model's own top prediction
    comparison = []
    for i, (start_f, end_f, _) in enumerate(spans):
        if start_f is None:
            continue
        wi = flat_word_index[i]
        expected_tid = flat_targets[i]
        span_probs = probs[start_f:end_f].mean(axis=0)
        top_id = int(np.argmax(span_probs))
        # predicted phone must go through the SAME canonicalization expected already has
        # (eris_fixes.canon_phones), or notation-only differences like r/ɹ score as fake errors.
        predicted_phone = pc.canon_single(id_to_token[top_id])
        comparison.append({
            'word': word_phone_rows[wi]['word'], 'word_index': wi,
            'expected': pc.canon_single(id_to_token[expected_tid]), 'predicted': predicted_phone,
            'expected_probability': float(span_probs[expected_tid]),
            'predicted_probability': float(span_probs[top_id]),
            'start': round(start_f * frame_seconds, 4), 'end': round(end_f * frame_seconds, 4),
            # context for connected-speech rules (see pasketti_classifier.ELIDABLE_FINAL_STOPS)
            'is_word_final': (i + 1 == len(flat_targets)) or (flat_word_index[i + 1] != wi),
            'next_expected': id_to_token[flat_targets[i + 1]] if i + 1 < len(flat_targets) else '',
            'prev_expected': id_to_token[flat_targets[i - 1]] if i > 0 and flat_word_index[i - 1] == wi else '',
        })

    # --- classify (the fix)
    # Flap tolerance is a per-population decision, read from assessment_config.json
    # (error_signals.enable_flap_tolerance) - see eris/classifier.py CONSONANT_LENITIONS.
    classification = pc.classify_recording(
        comparison, enable_flap_tolerance=flap_tolerance_enabled()
    )

    full_report = {
        'schema_version': '5.0-pasketti-only',
        'recording': {'recording_id': recording_id, 'duration_s': round(duration, 4),
                      'reference_text': reference_text},
        # Everything the model heard, free of the expected phones (forced alignment only scores
        # the expected ones and ignores any other sounds): 1C uses it to refuse "em" for "m".
        'heard_phones': heard,
        'config': {'low_expected_prob': pc.LOW_EXPECTED_PROB, 'high_predicted_prob': pc.HIGH_PREDICTED_PROB,
                   'missing_espeak_symbols': missing, 'inference_time_s': round(infer_s, 3)},
        **classification,
    }
    if save_report:
        out_path = output_dir / f'{recording_id}_pasketti_eris_report.json'
        out_path.write_text(json.dumps(full_report, ensure_ascii=False, indent=2), encoding='utf-8')
        full_report['report_path'] = str(out_path)
    if verbose:
        s = classification['summary']
        print(f"{recording_id}: {s['total_expected_phones']} phones | "
              f"raw error rate {s['error_rate_raw']} -> after reduction handling {s['error_rate_after_reduction_handling']} | "
              f"{len(classification['candidate_errors'])} candidate errors")
    return full_report
