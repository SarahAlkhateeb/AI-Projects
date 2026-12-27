# Literature check (read on 27 Dec 2026; corrections to PLAN.md section 1 and 8)

| Source | What PLAN.md / the brief says | What the paper says |
|---|---|---|
| arXiv 2604.26460 (Sawant, ICML 2026 workshop) | LLM judges disagree with authorship models, \|r\| < 0.07 | Confirmed, with a limit: one authorship model (LUAR), one LLM judge (GLM-4 32B), 50 blog authors, one generator. Pearson r: LUAR vs judge 0.013, LUAR vs function-word cosine 0.026, judge vs function-word cosine 0.067. So the non-LLM metrics also disagree with each other. Real-author LUAR ceiling 0.756, cross-author floor 0.626, every prompting method 0.48-0.51, i.e. BELOW the floor. |
| arXiv 2607.29168 (Halvani & Titze) | On spoken YouTube transcripts, n-gram verifiers (COAV, LambdaG) beat transformer embeddings | Confirmed, but the data is GERMAN video transcribed with Whisper (150 speakers, 2 videos each, 3 domains, 60 test pairs per domain, texts cut to 5,000 characters). With POSNoise masking: COAV AUC 0.88-0.91, LambdaG 0.86-0.91; transformer methods mostly 0.55-0.86 and they lose ground under masking. Hyper-parameters are not in the paper. No English result, no length curve. |
| arXiv 2311.07564 (Aggazzotti et al., TACL) | LUAR degrades under strict topic control | Confirmed: on Fisher phone-call transcripts LUAR AUC is 0.80 (base), 0.71 (hard), 0.55 (harder, same topic for different speakers). Character n-grams fall the same way (0.81 / 0.71 / 0.57). So topic control hurts every method, not only embeddings. Performance levels off after about 75 utterances. |
| arXiv 2403.08462 (LambdaG, Nini et al.) | not cited | Source of the grammar-likelihood verifier. Paper settings: 10-gram Kneser-Ney, 100 reference samples (stable from 30), POSNoise masking, 1,000-2,000 tokens are enough. |

Consequence: no single verifier is trusted. Each had to pass validity on our own real text, at least two must agree,
and every result is read against the unstyled and few-shot controls.
