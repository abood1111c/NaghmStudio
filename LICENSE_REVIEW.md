# Model and dataset license review

Audit date: 2026-12-31. This is a technical risk register, not legal advice.

## Enabled / integrated components

| Component | Code / checkpoint statement | Deployment caution |
|---|---|---|
| ACE-Step 1.5 XL-SFT | The current official Hugging Face model card labels the XL-SFT model MIT and describes it as commercial-ready, stating generated music can be used commercially. | GitHub issue #1392, opened 20 Nov 2026, remained open in the 31 Dec 2026 review and asks for explicit clarification that MIT covers the downloaded weights and all output/distribution use cases. Preserve both facts: the model card's commercial-use statement is positive evidence, but the unresolved request means obtain direct written clarification for paid resale/distribution and keep source/license notices with deployed weights. |
| HeartMuLa OSS 3B + HeartCodec | Official project/model metadata reports Apache-2.0. | Verify the exact downloaded model cards and notices for each pinned checkpoint at deployment. Multilingual claims are not proof of Gulf dialect accuracy. |
| BS-RoFormer two-stem checkpoint | The referenced checkpoint card declares MIT; its SHA-256 is pinned by the installer. | The checkpoint card/license does not automatically settle rights in all training data used to create it. Review provenance and permitted commercial use before paid deployment. |
| `python-audio-separator` | Runtime project is MIT. | Every model checkpoint has a separate license. The runtime package license is not a grant for every model it can download. |

## Deliberately gated or excluded

- YuE2 is excluded from the installer because the referenced weights are CC BY-NC 4.0. A non-commercial license is not suitable for a paid music-generation service without a separate agreement.
- MuLaCover is excluded because the released weights/output conditions carry non-commercial restrictions unless separate permission is obtained.
- DiffRhythm is catalogued as not integrated. It is not exposed in the engine selector and must pass language coverage, local adapter and quality acceptance before it is considered production-ready.

## Required data rights

Before model adaptation, collect original or explicitly licensed recordings, lyrics/transcripts, language/dialect labels, singer/speaker consent where voices are present, and a traceable license/rights-holder record. Do not build an imitation model for a named singer without documented permission. The validator in `scripts/validate-training-manifest.py` checks metadata and file integrity; it does not grant rights, produce tensors or train weights. The Training page separately invokes the official ACE-Step tensor-preprocessing and LoRA-training CLI after validation.

## Upstream references

- ACE-Step repository/model card: https://github.com/ACE-Music/ACE-Step-1.5 and https://huggingface.co/ACE-Music/acestep-v15-xl-sft
- ACE-Step model-license clarification discussion: https://github.com/ACE-Music/ACE-Step-1.5/issues/1392
- HeartMuLa project: https://github.com/HeartMuLa/heartlib
- Separator runtime: https://github.com/nomadkaraoke/python-audio-separator
- BS-RoFormer checkpoint listing: https://huggingface.co/Politrees/UVR_resources
- YuE: https://github.com/multimodal-art-projection/YuE
- DiffRhythm: https://github.com/ASLP-lab/DiffRhythm
