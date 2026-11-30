"""Plain-language changelogs for the versions made before changelogs were generated. Metric deltas are computed from the records; the words are
written here, and what was never recorded is marked in `unknowns`."""
from pathlib import Path

from voice_agent.train import changelog as cl
from voice_agent.train import registry
from voice_agent.train.run import HYPOTHESES

NO_MANIFEST = "which training rows were used: no manifest was kept for this version"

INTENT = {
    "1.0.0": {"summary": "First shadow model: learns the objection and intent examples from the script library plus AI-written paraphrases of them.",
              "features": ["character n-grams and word TF-IDF into a logistic regression"], "fixes": [], "unknowns": [NO_MANIFEST],
              "data": "export (780 rows) plus 1,145 AI paraphrases"},
    "1.1.0": {"summary": "Adds real slot-answer phrasings and the evaluation examples as training data.",
              "features": [], "fixes": ["ordinary short answers such as 'RCC है' or '20 by 50 feet' were taken for questions"], "unknowns": [NO_MANIFEST],
              "data": "adds about 660 real slot-answer phrasings (from the eval cases, personas and parser tests) and the library seeds"},
    "1.2.0": {"summary": "Adds question-word and question-mark features so short questions are not taken for answers.",
              "features": ["question words (kya, kitna, kaise, क्या, कैसे ...) and the '?' mark"], "fixes": ["'warranty kitni hai?' was taken for an answer"], "unknowns": [NO_MANIFEST],
              "data": "same data as 1.1.0"},
    "2.0.0": {"summary": "Trained on the real human sales-call corpus (3,325 labelled customer turns from 308 calls) as well as the script library; the label set grows.",
              "features": [], "fixes": ["noise such as '[inaudible]' and a lone 'hello' is left out of training", "a plain 'हाँ जी' after a question counts as an answer",
                                        "corpus 'other' turns are capped at 1,500 so they do not swamp the model"], "unknowns": [],
              "data": "adds the human-call corpus (labels are model output, not gold)"},
    "2.0.1": {"summary": "A text normaliser (spelling variants such as महंगा / महँगा) and consonant-skeleton word features, so Devanagari and Roman spellings share features.",
              "features": ["spelling normaliser", "consonant-skeleton words (weight 0.5)"], "fixes": ["'बहुत महंगा है' was taken for a question instead of a price objection"],
              "unknowns": [], "data": "the same data as 2.0.0 (retrained from its manifest)",
              "notes": "Not stable: it is 3.5 points lower than 2.0.0 on the 57 real bot turns, so the gate refuses it."},
}
CHOOSER = {"1.0.0": {"summary": "First reply chooser: ranks the replies the controller could say next from the customer's intent and the call so far, learned from how human "
                                "agents answered in the corpus. Shadow only.", "features": ["customer label, call summary and previous act into a logistic regression"],
                     "fixes": [], "unknowns": [], "data": "customer label -> the agent's next move, from the human-call corpus (4,189 pairs)"}}
VERDICTS = {"2.0.0-exp.1": "promoted", "2.0.0-exp.2": "discarded", "2.0.0-exp.3": "discarded", "2.0.0-exp.4": "kept"}
VARIANT_OF = {"2.0.0-exp.1": "no context", "2.0.0-exp.2": "+prev", "2.0.0-exp.3": "+prev+prev_customer", "2.0.0-exp.4": "+prev+prev_customer+summary"}


def backfill_changelogs(directory: Path, conn=None) -> list[str]:
    done = []
    for family, texts in (("intent", INTENT), ("reply-chooser", CHOOSER)):
        all_runs, _ = registry.runs(directory, conn, family)
        for version, record in sorted(all_runs.items(), key=lambda kv: registry.semver_key(kv[0])):
            if not registry.is_release(version):
                name = VARIANT_OF.get(version)
                hypothesis, variant = HYPOTHESES.get(name, ("", name or ""))
                baseline = all_runs.get(f"{registry.base_of(version)}-exp.1") if not version.endswith("-exp.1") else None
                changelog = cl_exp = cl.experiment_changelog(record, baseline, hypothesis, variant, record.get("note") or "")
                cl_exp["verdict"] = VERDICTS.get(version, "pending")
            else:
                text = texts.get(version)
                parent = all_runs.get(record.get("parent") or "")
                changelog = cl.release_changelog(record, parent, directory, record.get("note") or "")
                if text:
                    changelog.update(summary=text["summary"], features=text["features"] + changelog["features"], fixes=text["fixes"], unknowns=text["unknowns"],
                                     notes=text.get("notes") or changelog.get("notes"))
                    changelog["data"] = {**changelog["data"], "description": text["data"]}
                else:
                    changelog["unknowns"] = ["written automatically: no hand-written history for this version"]
            registry.register({**record, "changelog": changelog}, directory, conn)
            done.append(f"{family}:{version}")
    return done
