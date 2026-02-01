"""Legal theory detection for ARRS.

Identifies evidence supporting legal theories in administrative proceedings.
Supports pattern matching and optional Claude API deep analysis.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class TheoryIndicator:
    """A pattern that indicates a legal theory may apply."""

    pattern: str
    strength: str  # "strong", "moderate", "weak"
    description: str = ""

    @property
    def compiled(self) -> re.Pattern:
        return re.compile(self.pattern, re.IGNORECASE)


@dataclass
class LegalTheory:
    """A legal theory with its detection indicators."""

    id: str
    name: str
    description: str
    statute: str = ""
    indicators: list[TheoryIndicator] = field(default_factory=list)

    def score_text(self, text: str) -> dict:
        matches = []
        for indicator in self.indicators:
            for match in indicator.compiled.finditer(text):
                start = max(0, match.start() - 100)
                end = min(len(text), match.end() + 100)
                context = text[start:end]
                matches.append(
                    {
                        "pattern": indicator.pattern,
                        "strength": indicator.strength,
                        "match": match.group(),
                        "context": context.strip(),
                        "position": match.start(),
                    }
                )

        if not matches:
            return {"score": 0, "confidence": "none", "matches": []}

        strength_weights = {"strong": 3, "moderate": 2, "weak": 1}
        total = sum(strength_weights.get(m["strength"], 1) for m in matches)
        max_possible = len(self.indicators) * 3

        score = min(total / max(max_possible, 1), 1.0)
        if score >= 0.6:
            confidence = "high"
        elif score >= 0.3:
            confidence = "moderate"
        else:
            confidence = "low"

        return {
            "score": round(score, 3),
            "confidence": confidence,
            "matches": matches,
            "match_count": len(matches),
        }


# Built-in legal theories
BUILTIN_THEORIES = [
    LegalTheory(
        id="arbitrary_capricious",
        name="Arbitrary and Capricious",
        description="Agency action that is arbitrary, capricious, an abuse of discretion, "
        "or otherwise not in accordance with law.",
        statute="APA § 706(2)(A), 5 U.S.C. § 706",
        indicators=[
            TheoryIndicator(
                r"ignored\s+(the\s+)?evidence",
                "strong",
                "Agency ignored evidence in the record",
            ),
            TheoryIndicator(
                r"failed\s+to\s+consider",
                "strong",
                "Agency failed to consider relevant factors",
            ),
            TheoryIndicator(
                r"no\s+rational\s+(basis|connection|explanation)",
                "strong",
                "No rational basis for decision",
            ),
            TheoryIndicator(
                r"contrary\s+to\s+(the\s+)?evidence",
                "strong",
                "Decision contrary to record evidence",
            ),
            TheoryIndicator(
                r"did\s+not\s+address",
                "moderate",
                "Failed to address significant comments",
            ),
            TheoryIndicator(
                r"cursory\s+(analysis|review|examination)",
                "moderate",
                "Cursory analysis of key issues",
            ),
            TheoryIndicator(
                r"without\s+explanation",
                "moderate",
                "Changed position without explanation",
            ),
            TheoryIndicator(
                r"inadequate\s+(explanation|reasoning|analysis)",
                "moderate",
                "Inadequate explanation",
            ),
            TheoryIndicator(
                r"boilerplate\s+(response|language|denial)",
                "weak",
                "Boilerplate response to substantive concerns",
            ),
        ],
    ),
    LegalTheory(
        id="procedural_violation",
        name="Procedural Violation",
        description="Failure to follow required procedures under APA or agency regulations.",
        statute="APA § 553-554, 5 U.S.C. § 553",
        indicators=[
            TheoryIndicator(
                r"no\s+(public\s+)?notice",
                "strong",
                "Failed to provide required notice",
            ),
            TheoryIndicator(
                r"denied\s+(the\s+)?opportunity\s+to\s+(comment|respond|participate)",
                "strong",
                "Denied opportunity to participate",
            ),
            TheoryIndicator(
                r"ex\s+parte\s+(communication|contact|meeting)",
                "strong",
                "Improper ex parte communication",
            ),
            TheoryIndicator(
                r"failed\s+to\s+(follow|comply\s+with)\s+(its\s+own\s+)?(regulations?|rules?|procedures?)",
                "strong",
                "Failed to follow own regulations",
            ),
            TheoryIndicator(
                r"insufficient\s+(comment\s+)?period",
                "moderate",
                "Insufficient comment period",
            ),
            TheoryIndicator(
                r"not\s+included\s+in\s+(the\s+)?record",
                "moderate",
                "Materials not included in record",
            ),
            TheoryIndicator(
                r"retroactiv(e|ely)\s+(appl|enforc)",
                "moderate",
                "Retroactive application of rules",
            ),
        ],
    ),
    LegalTheory(
        id="bad_faith",
        name="Bad Faith / Improper Purpose",
        description="Agency acted in bad faith or with improper purpose.",
        statute="",
        indicators=[
            TheoryIndicator(
                r"predetermined?\s+(outcome|conclusion|result|decision)",
                "strong",
                "Outcome was predetermined",
            ),
            TheoryIndicator(
                r"political\s+(pressure|motivation|interference|influence)",
                "strong",
                "Political interference in decision",
            ),
            TheoryIndicator(
                r"(bias|biased|prejudg)",
                "strong",
                "Decision-maker was biased",
            ),
            TheoryIndicator(
                r"retali(ation|atory|ated)",
                "strong",
                "Retaliatory action",
            ),
            TheoryIndicator(
                r"conflict\s+of\s+interest",
                "moderate",
                "Conflict of interest",
            ),
            TheoryIndicator(
                r"selective\s+(enforcement|application|prosecution)",
                "moderate",
                "Selective enforcement",
            ),
            TheoryIndicator(
                r"(suppress|withh[eo]ld|conceal)(ed|ing)?\s+(evidence|information|documents?)",
                "strong",
                "Suppression of evidence",
            ),
        ],
    ),
    LegalTheory(
        id="nepa_violation",
        name="NEPA Violation",
        description="Failure to comply with the National Environmental Policy Act.",
        statute="42 U.S.C. § 4321 et seq.",
        indicators=[
            TheoryIndicator(
                r"no\s+(environmental\s+)?(impact\s+statement|EIS)",
                "strong",
                "No Environmental Impact Statement prepared",
            ),
            TheoryIndicator(
                r"categorical\s+exclusion.{0,50}(improper|inappropriate|wrong)",
                "strong",
                "Improper categorical exclusion",
            ),
            TheoryIndicator(
                r"(segment|tiering|piecemeal)(ed|ing)?",
                "moderate",
                "Improper segmentation of analysis",
            ),
            TheoryIndicator(
                r"cumulative\s+(impact|effect).{0,50}(fail|ignor|omit|not\s+consider)",
                "strong",
                "Failed to analyze cumulative impacts",
            ),
            TheoryIndicator(
                r"(no|inadequate|insufficient)\s+alternatives?\s+analysis",
                "strong",
                "Inadequate alternatives analysis",
            ),
            TheoryIndicator(
                r"finding\s+of\s+no\s+significant\s+impact.{0,50}(improper|unsupported|flawed)",
                "strong",
                "Flawed FONSI",
            ),
            TheoryIndicator(
                r"(mitigat|mitigation).{0,50}(inadequate|insufficient|vague|unenforceable)",
                "moderate",
                "Inadequate mitigation measures",
            ),
        ],
    ),
    LegalTheory(
        id="statutory_authority_exceeded",
        name="Statutory Authority Exceeded",
        description="Agency action exceeds the scope of statutory authority.",
        statute="APA § 706(2)(C), 5 U.S.C. § 706",
        indicators=[
            TheoryIndicator(
                r"(exceed|beyond)\s+(its\s+)?(statutory\s+)?(authority|jurisdiction|power)",
                "strong",
                "Exceeded statutory authority",
            ),
            TheoryIndicator(
                r"ultra\s+vires",
                "strong",
                "Ultra vires agency action",
            ),
            TheoryIndicator(
                r"not\s+authorized\s+by\s+(the\s+)?(statute|act|law|congress)",
                "strong",
                "Action not authorized by statute",
            ),
            TheoryIndicator(
                r"(expand|broaden|extend)(ed|ing)?\s+(its\s+)?(authority|reach|scope|jurisdiction)",
                "moderate",
                "Expanded scope of authority",
            ),
            TheoryIndicator(
                r"(creative|novel|unprecedented)\s+(interpretation|reading|construction)",
                "moderate",
                "Novel interpretation of authority",
            ),
            TheoryIndicator(
                r"major\s+questions?\s+doctrine",
                "moderate",
                "Major questions doctrine issue",
            ),
        ],
    ),
]


class LegalTheoryAnalyzer:
    """Analyzes documents for evidence supporting legal theories."""

    def __init__(self, theories: Optional[list[LegalTheory]] = None, claude_client=None):
        self.theories = theories or BUILTIN_THEORIES
        self.claude_client = claude_client

    def add_theory(self, theory: LegalTheory):
        self.theories.append(theory)

    def analyze_document(self, text: str, theory_ids: Optional[list[str]] = None) -> list[dict]:
        theories = self.theories
        if theory_ids:
            theories = [t for t in self.theories if t.id in theory_ids]

        results = []
        for theory in theories:
            result = theory.score_text(text)
            result["theory_id"] = theory.id
            result["theory_name"] = theory.name
            result["statute"] = theory.statute
            if result["score"] > 0:
                results.append(result)

        results.sort(key=lambda x: x["score"], reverse=True)
        return results

    def deep_analyze(self, text: str, theory: LegalTheory) -> Optional[dict]:
        """Use Claude API for deeper analysis of a specific excerpt."""
        if self.claude_client is None:
            return None

        prompt = f"""Analyze the following excerpt from an administrative record for evidence
supporting the legal theory: {theory.name}

Theory description: {theory.description}
Applicable statute: {theory.statute}

Excerpt:
{text[:4000]}

Provide your analysis in JSON format with:
- "supports_theory": boolean
- "confidence": "high"/"moderate"/"low"
- "reasoning": brief explanation
- "key_phrases": list of specific phrases that support/undermine the theory
- "recommendation": what further evidence to look for"""

        try:
            response = self.claude_client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=1024,
                messages=[{"role": "user", "content": prompt}],
            )
            content = response.content[0].text
            return json.loads(content)
        except Exception as e:
            logger.error(f"Claude API analysis failed: {e}")
            return None

    def load_theories_from_config(self, config: dict):
        """Load custom theories from a case configuration."""
        for tc in config.get("legal_theories", []):
            indicators = []
            for strength in ("strong", "moderate", "weak"):
                for pattern in tc.get("indicators", {}).get(strength, []):
                    indicators.append(TheoryIndicator(pattern, strength))

            theory = LegalTheory(
                id=tc["id"],
                name=tc.get("name", tc["id"]),
                description=tc.get("description", ""),
                statute=tc.get("statute", ""),
                indicators=indicators,
            )
            self.add_theory(theory)
