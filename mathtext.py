"""Light maths support for text PDFs: symbols are made searchable by adding their names to the search text
(so the question 'integral' finds a passage that only contains the symbol). The stored/displayed text is unchanged."""
import re

_NAMES = {
    "∫": "integral", "∬": "double integral", "∮": "contour integral", "∑": "summation sum", "Σ": "sigma summation sum",
    "∏": "product", "Π": "pi product", "√": "square root", "∛": "cube root", "∂": "partial derivative", "∇": "gradient nabla",
    "∞": "infinity", "≈": "approximately equal", "≠": "not equal", "≤": "less than or equal", "≥": "greater than or equal",
    "≡": "equivalent congruent", "∝": "proportional", "∈": "element of", "∉": "not element of", "⊂": "subset", "⊆": "subset",
    "∪": "union", "∩": "intersection", "∅": "empty set", "→": "arrow maps to implies", "⇒": "implies", "⇔": "if and only if",
    "∀": "for all", "∃": "there exists", "±": "plus minus", "×": "times multiplication", "÷": "division", "·": "dot product",
    "°": "degrees", "∠": "angle", "⊥": "perpendicular", "∥": "parallel", "∴": "therefore", "∵": "because", "‖": "norm",
    "ℝ": "real numbers", "ℕ": "natural numbers", "ℤ": "integers", "ℚ": "rational numbers", "ℂ": "complex numbers",
    "α": "alpha", "β": "beta", "γ": "gamma", "Γ": "gamma", "δ": "delta", "Δ": "delta change", "ε": "epsilon", "ζ": "zeta",
    "η": "eta", "θ": "theta", "Θ": "theta", "λ": "lambda", "Λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi", "π": "pi",
    "ρ": "rho", "σ": "sigma", "τ": "tau", "φ": "phi", "Φ": "phi", "χ": "chi", "ψ": "psi", "Ψ": "psi", "ω": "omega", "Ω": "omega",
}
_POWERS = [(r"\^2\b", "squared"), (r"\^3\b", "cubed"), (r"\^\(?-1\)?", "inverse reciprocal"),
           (r"\^\(?1/2\)?", "square root"), (r"_\w", "subscript index")]
_SYMBOLS = re.compile("[" + "".join(map(re.escape, _NAMES)) + "]")


def names(text):
    """Words describing the symbols found in `text` ('' if there are none)."""
    found = []
    for ch in _SYMBOLS.findall(text or ""):
        w = _NAMES[ch]
        if w not in found:
            found.append(w)
    for pat, word in _POWERS:
        if re.search(pat, text or "") and word not in found:
            found.append(word)
    return " ".join(found)


def expand(text):
    extra = names(text)
    return f"{text}\n{extra}" if extra else text
