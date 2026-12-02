# anki_mc_quiz/__init__.py
#
# Entry point for the Anki Multiple Choice Quiz addon.
# Anki loads this file automatically when the addon is installed.
#
# What happens here:
#   1. We hook into Anki's startup sequence
#   2. Once the main window is ready, we check if our note type exists
#   3. If it doesn't exist yet, we create it (first-time install)

from aqt.qt import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QTextEdit, QPlainTextEdit, QComboBox, QPushButton, QTabWidget, QWidget,
    QListWidget, QAbstractItemView,
    QLineEdit, QFileDialog, QMessageBox,
    QScrollArea, QFrame, QApplication, QStyle, Qt, QEvent
)
from aqt import mw, gui_hooks
from aqt.tagedit import TagEdit

from .i18n import _STRINGS, _t, _set_lang, get_lang
from .parsers import (
    parse_questions, parse_questions_report,
    parse_cloze, _escape_search, _render_content,
    _anki_tags_to_obsidian, _render_template, _yaml_quote,
    _build_obsidian_note, build_mc_prompt,
    _has_visible_plain_text, _clamp_num_choices,
    MIN_NOTE_CHOICES, MAX_NOTE_CHOICES, DEFAULT_NUM_CHOICES, _CHOICE_LETTERS,
)




# ---------------------------------------------------------------------------
# Note type definition
# ---------------------------------------------------------------------------

# This is the name that will appear in Anki's note type list.
NOTE_TYPE_NAME = "Multiple Choice Quiz"

_PROMPT_CLOZE = {
    "pt": (
        "Crie um Relatório Personalizado transformando todos os conceitos das fontes "
        "em flashcards no formato Cloze.\n\n"
        "Formato obrigatório — cada card deve ocupar exatamente UMA linha isolada:\n"
        "{{c1::termo ou conceito}} é/são [definição ou contexto em uma frase].\n\n"
        "Regras:\n"
        "- Uma linha por card, seguida de uma linha em branco\n"
        "- Nunca agrupe vários cards no mesmo parágrafo\n"
        "- Use apenas {{c1::}}, sem {{c2::}} ou outras numerações\n"
        "- Sem numeração, títulos, subtítulos ou texto introdutório\n"
        "- Sem duplicatas\n\n"
        "Exemplo correto:\n"
        "{{c1::TCP/IP}} é o conjunto de protocolos que governa a transmissão de dados na internet.\n\n"
        "{{c1::DNS}} é o sistema responsável por traduzir nomes de domínio em endereços IP.\n\n"
        "CÓDIGO: se um card precisar de um trecho de código, coloque-o num bloco delimitado "
        "por três crases (```), com o nome da linguagem logo após as crases de abertura "
        "(```python, ```java, ```cpp, ...), LOGO ABAIXO da frase do card e SEM linha em "
        "branco entre a frase e o bloco — a linha em branco só separa cards diferentes. "
        "Nunca escreva código solto e preserve a indentação. Exemplo:\n"
        "{{c1::print}} exibe um valor na saída padrão em Python.\n"
        "```python\n"
        "print(\"olá\")\n"
        "```"
    ),
    "en": (
        "Create a Custom Report transforming all the concepts from the sources "
        "into Cloze flashcards.\n\n"
        "Required format — each card must occupy exactly ONE isolated line:\n"
        "{{c1::term or concept}} is/are [definition or context in one sentence].\n\n"
        "Rules:\n"
        "- One card per line, followed by a blank line\n"
        "- Never group multiple cards in the same paragraph\n"
        "- Use only {{c1::}}, no {{c2::}} or other numbering\n"
        "- No numbering, titles, subtitles, or introductory text\n"
        "- No duplicates\n\n"
        "Correct example:\n"
        "{{c1::TCP/IP}} is the set of protocols that governs data transmission on the internet.\n\n"
        "{{c1::DNS}} is the system responsible for translating domain names into IP addresses.\n\n"
        "CODE: if a card needs a code snippet, put it in a fenced block delimited by three "
        "backticks (```), with the language name right after the opening backticks "
        "(```python, ```java, ```cpp, ...), RIGHT BELOW the card's sentence and WITH NO "
        "blank line between the sentence and the block — the blank line only separates "
        "different cards. Never write code loose, and preserve the indentation. Example:\n"
        "{{c1::print}} outputs a value to standard output in Python.\n"
        "```python\n"
        "print(\"hello\")\n"
        "```"
    ),
}


def _prompt_mc(num_choices: int = DEFAULT_NUM_CHOICES) -> str:
    return build_mc_prompt(num_choices=num_choices, lang=get_lang())


def _prompt_cloze() -> str:
    return _PROMPT_CLOZE.get(get_lang(), _PROMPT_CLOZE["pt"])

# These are the fields the user will fill in when creating a card.
# "Explanation" is optional — the card will work without it.
FIELDS = [
    "Question",   # The question text
    "A",          # Choice A
    "B",          # Choice B
    "C",          # Choice C (optional — leave blank to hide)
    "D",          # Choice D (optional — leave blank to hide)
    "E",          # Choice E (optional — leave blank to hide)
    "Answer",     # The correct letter: A, B, C, D, or E
    "Explanation"  # Optional explanation shown after answering
]

# Front template: what the user sees BEFORE answering.
# Uses HTML + CSS + JavaScript.
# Anki replaces {{FieldName}} with the actual field content at display time.
#
# HOW SHUFFLING WORKS:
#   1. Anki renders all filled choices as hidden <span> tags with their data
#   2. JavaScript reads those spans, builds an array of {letter, text} objects
#   3. Fisher-Yates shuffle randomizes the array order
#   4. JS dynamically creates the visible buttons in the new shuffled order
#   5. Each button keeps data-letter pointing to the ORIGINAL letter (A, B, etc.)
#      so the Answer field comparison always works correctly
FRONT_TEMPLATE = """
<script src="_amcq_highlight.min.js"></script>
<script src="_amcq_highlight_ln.min.js"></script>
<script>
  // Colorize ```code``` blocks. highlight.js loads asynchronously from the
  // media folder, so poll until it's ready, then highlight every <pre><code>
  // (including code inside choices injected by the quiz script) exactly once.
  function __amcqHl(tries) {
    tries = tries || 0;
    if (typeof hljs === "undefined") {
      if (tries < 50) setTimeout(function () { __amcqHl(tries + 1); }, 40);
      return;
    }
    document.querySelectorAll("pre code").forEach(function (el) {
      if (el.dataset.amcqDone) return;
      el.dataset.amcqDone = "1";
      try { hljs.highlightElement(el); } catch (e) {}
      try { if (typeof hljs.lineNumbersBlock === "function") hljs.lineNumbersBlock(el); } catch (e) {}
    });
  }
</script>
<div class="quiz-card">

  <!-- Question -->
  <div class="question">{{Question}}</div>

  <!-- Hidden data sources — Anki fills these in, JS reads them.
       The {{#X}}...{{/X}} syntax means: only render if field X is not empty. -->
  <div id="raw-choices" style="display:none">
    {{#A}}<span data-letter="A">{{A}}</span>{{/A}}
    {{#B}}<span data-letter="B">{{B}}</span>{{/B}}
    {{#C}}<span data-letter="C">{{C}}</span>{{/C}}
    {{#D}}<span data-letter="D">{{D}}</span>{{/D}}
    {{#E}}<span data-letter="E">{{E}}</span>{{/E}}
  </div>

  <!-- Buttons will be injected here by JavaScript after shuffling -->
  <div class="choices" id="choices"></div>

  <!-- Feedback message shown after the user picks an answer -->
  <div class="feedback" id="feedback"></div>

</div>

<script>
  // IIFE — Immediately Invoked Function Expression.
  // Wrapping everything in (() => { ... })() creates a brand new isolated scope
  // every time the card loads. Without this, Anki reuses the same JS context
  // across cards, causing variable conflicts (answered, correctAnswer, etc.)
  // that break the second card onward.
  (() => {

    const correctAnswer = "{{Answer}}".trim().toUpperCase();

    // Tracks whether the user has already answered (prevents double-clicking).
    let answered = false;

    // Helper: ignore choices that are empty or contain only whitespace/empty HTML
    // (e.g. &nbsp;, <br>, <div><br></div> left by Anki's editor), while keeping
    // media-only choices (images, SVG, audio, MathJax).
    const hasContent = span => {
      const visibleText = (span.textContent || "")
        .replace(/[\\s\\u00A0\\u200B-\\u200D\\uFEFF]+/g, "");
      if (visibleText.length > 0) return true;
      return Boolean(
        span.querySelector("img, svg, audio, video, canvas, iframe, object, math, mjx-container")
      );
    };

    // ── Step 1: Collect filled choices from direct child spans ───────────
    const rawSpans = document.querySelectorAll("#raw-choices > span[data-letter]");

    // Convert to a plain JS array of { letter, text }, dropping empty entries
    const choices = Array.from(rawSpans)
      .filter(hasContent)
      .map(span => ({
        letter: span.dataset.letter,        // "A", "B", "C", etc.
        text:   span.innerHTML.trim()       // The actual choice text (may contain HTML)
      }));

    // ── Step 2: Shuffle using Fisher-Yates algorithm ─────────────────────
    // Standard unbiased shuffle — every permutation is equally likely.
    // Iterates backwards, swapping each element with a random earlier one.
    for (let i = choices.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [choices[i], choices[j]] = [choices[j], choices[i]];
    }

    // ── Step 3: Render shuffled buttons into the DOM ─────────────────────
    // Visual labels are always shown as A, B, C, D in order.
    // The original letter (data-letter) is kept hidden for answer checking.
    const visualLabels = ["A", "B", "C", "D", "E"];
    const container = document.getElementById("choices");
    container.innerHTML = "";

    choices.forEach((choice, index) => {
      const btn = document.createElement("button");
      btn.className = "choice";
      btn.dataset.letter = choice.letter;          // original letter — used to check Answer
      btn.dataset.visual  = visualLabels[index];   // visual label — always A, B, C, D in order
      btn.onclick = () => selectChoice(btn);

      btn.innerHTML =
        '<span class="letter">' + visualLabels[index] + '</span>' +
        '<span class="text">'   + choice.text         + '</span>';

      container.appendChild(btn);
    });

    // ── Step 4: Handle user click ─────────────────────────────────────────
    function selectChoice(button) {
      if (answered) return;
      answered = true;

      // Compare the ORIGINAL letter against the Answer field
      const chosen = button.dataset.letter.toUpperCase();
      const allButtons = document.querySelectorAll(".choice");
      allButtons.forEach(btn => btn.disabled = true);

      const feedback = document.getElementById("feedback");

      if (chosen === correctAnswer) {
        button.classList.add("correct");
        feedback.textContent = "%%AMCQ_CORRECT%%";
        feedback.className = "feedback correct-msg";
      } else {
        button.classList.add("wrong");
        // Show the visual label (A/B/C/D) of the correct answer in the feedback
        let correctVisual = "";
        allButtons.forEach(btn => {
          if (btn.dataset.letter.toUpperCase() === correctAnswer) {
            btn.classList.add("correct");
            correctVisual = btn.dataset.visual;
          }
        });
        feedback.textContent = "%%AMCQ_WRONG%%" + correctVisual + ".";
        feedback.className = "feedback wrong-msg";
      }
    }

    // Highlight any ```code``` blocks in the question and the injected choices.
    __amcqHl();

  })(); // End of IIFE — executes immediately, scope is discarded after
</script>
"""

# Back template: what the user sees AFTER flipping the card.
# The front already showed the interactive quiz — the back confirms the answer
# and shows the explanation. Choices are rendered in original order (A, B, C, D)
# with the correct one highlighted in green.
BACK_TEMPLATE = """
<script src="_amcq_highlight.min.js"></script>
<script src="_amcq_highlight_ln.min.js"></script>
<script>
  // Same highlighter as the front: poll until highlight.js is loaded, then
  // colorize every <pre><code> once (question, choices, and explanation).
  function __amcqHl(tries) {
    tries = tries || 0;
    if (typeof hljs === "undefined") {
      if (tries < 50) setTimeout(function () { __amcqHl(tries + 1); }, 40);
      return;
    }
    document.querySelectorAll("pre code").forEach(function (el) {
      if (el.dataset.amcqDone) return;
      el.dataset.amcqDone = "1";
      try { hljs.highlightElement(el); } catch (e) {}
      try { if (typeof hljs.lineNumbersBlock === "function") hljs.lineNumbersBlock(el); } catch (e) {}
    });
  }
</script>
<div class="quiz-card">

  <!-- Question repeated for context -->
  <div class="question">{{Question}}</div>

  <!-- Hidden data — JS reads these to render the choices -->
  <div id="raw-choices-back" style="display:none">
    {{#A}}<span data-letter="A">{{A}}</span>{{/A}}
    {{#B}}<span data-letter="B">{{B}}</span>{{/B}}
    {{#C}}<span data-letter="C">{{C}}</span>{{/C}}
    {{#D}}<span data-letter="D">{{D}}</span>{{/D}}
    {{#E}}<span data-letter="E">{{E}}</span>{{/E}}
  </div>

  <!-- Choices rendered by JS -->
  <div class="choices" id="choices-back"></div>

  <!-- Correct answer banner -->
  <div class="correct-banner" id="correct-banner"></div>

  <!-- Optional explanation — only shown if the field is filled -->
  {{#Explanation}}
  <div class="explanation">
    <span class="explanation-label">%%AMCQ_EXPLLABEL%%</span>
    {{Explanation}}
  </div>
  {{/Explanation}}

</div>

<script>
  (() => {
    const correctAnswer = "{{Answer}}".trim().toUpperCase();
    const visualLabels  = ["A", "B", "C", "D", "E"];

    const hasContent = span => {
      const visibleText = (span.textContent || "")
        .replace(/[\\s\\u00A0\\u200B-\\u200D\\uFEFF]+/g, "");
      if (visibleText.length > 0) return true;
      return Boolean(
        span.querySelector("img, svg, audio, video, canvas, iframe, object, math, mjx-container")
      );
    };

    // Collect filled choices in original order (no shuffle on the back)
    const rawSpans = document.querySelectorAll("#raw-choices-back > span[data-letter]");
    const choices  = Array.from(rawSpans)
      .filter(hasContent)
      .map(span => ({
        letter: span.dataset.letter,
        text:   span.innerHTML.trim()
      }));

    // Render choices as non-interactive divs, highlighting the correct one
    const container = document.getElementById("choices-back");
    container.innerHTML = "";

    choices.forEach((choice, index) => {
      const div = document.createElement("div");
      div.className = "choice";
      div.dataset.letter = choice.letter;

      // Highlight the correct answer in green
      if (choice.letter === correctAnswer) {
        div.classList.add("correct");
      }

      div.innerHTML =
        '<span class="letter">' + visualLabels[index] + '</span>' +
        '<span class="text">'   + choice.text         + '</span>';

      container.appendChild(div);
    });

    // Show a banner with the correct answer label
    const correctIndex = choices.findIndex(c => c.letter === correctAnswer);
    const correctVisual = correctIndex >= 0 ? visualLabels[correctIndex] : correctAnswer;
    const banner = document.getElementById("correct-banner");
    banner.textContent = "%%AMCQ_BANNER%%" + correctVisual;

    // Highlight any ```code``` blocks (question, choices, explanation).
    __amcqHl();
  })();
</script>
"""

# CSS styles shared between front and back templates.
# Anki applies this to both sides of the card automatically.
CARD_CSS = """
/* ── Paleta ───────────────────────────────────────────────────
   O escuro é o default — é o que o addon sempre mostrou, e vale
   para qualquer contexto onde a classe de tema não chegue. O Anki
   marca o modo noturno com .nightMode (.night_mode no AnkiDroid),
   por isso a ausência dessas classes é o sinal de tema claro. */
.card {
  --amcq-bg: #1a1a2e;
  --amcq-fg: #e0e0e0;
  --amcq-question: #ffffff;
  --amcq-surface: #16213e;
  --amcq-border: #0f3460;
  --amcq-hover: #0f3460;
  --amcq-accent: #e94560;
  --amcq-badge-bg: #0f3460;
  --amcq-badge-fg: #a0c4ff;
  --amcq-muted: #c0c0d0;
  --amcq-ok: #2ecc71;
  --amcq-ok-bg: #0d3b2e;
  --amcq-ok-on: #0d3b2e;
  --amcq-bad: #e74c3c;
  --amcq-bad-bg: #3b0d0d;
  --amcq-bad-on: #ffffff;
}

.card:not(.nightMode):not(.night_mode) {
  --amcq-bg: #fbfbfd;
  --amcq-fg: #1c1c28;
  --amcq-question: #0f0f1a;
  --amcq-surface: #ffffff;
  --amcq-border: #d5d9e2;
  --amcq-hover: #eef2fa;
  --amcq-accent: #c2185b;
  --amcq-badge-bg: #e6ecf8;
  --amcq-badge-fg: #1e4fa3;
  --amcq-muted: #4a4a5a;
  --amcq-ok: #1b7f4b;
  --amcq-ok-bg: #e6f6ed;
  --amcq-ok-on: #ffffff;
  --amcq-bad: #c0392b;
  --amcq-bad-bg: #fdecea;
  --amcq-bad-on: #ffffff;
}

/* ── Base card layout ─────────────────────────────────────── */
.card {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 16px;
  line-height: 1.6;
  background-color: var(--amcq-bg);
  color: var(--amcq-fg);
  margin: 0;
  padding: 0;
}

.quiz-card {
  max-width: 680px;
  margin: 0 auto;
  padding: 24px 20px;
}

/* ── Question ─────────────────────────────────────────────── */
.question {
  font-size: 17px;
  font-weight: 500;
  color: var(--amcq-question);
  margin-bottom: 20px;
  line-height: 1.5;
}

/* ── Choice buttons (front side) ──────────────────────────── */
.choices {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 16px;
}

.choice {
  display: flex;
  align-items: center;
  gap: 12px;
  background: var(--amcq-surface);
  border: 1px solid var(--amcq-border);
  border-radius: 8px;
  padding: 12px 16px;
  cursor: pointer;
  text-align: left;
  color: var(--amcq-fg);
  font-size: 15px;
  transition: background 0.15s, border-color 0.15s;
  width: 100%;
}

/* Hover effect — only when the button is still enabled */
.choice:not(:disabled):hover {
  background: var(--amcq-hover);
  border-color: var(--amcq-accent);
}

.choice:disabled {
  cursor: default;
}

/* Letter badge (A, B, C...) */
.choice .letter {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--amcq-badge-bg);
  color: var(--amcq-badge-fg);
  font-weight: 600;
  font-size: 13px;
  flex-shrink: 0;
}

/* ── Feedback states ──────────────────────────────────────── */

/* Correct answer highlight */
.choice.correct {
  background: var(--amcq-ok-bg);
  border-color: var(--amcq-ok);
}

.choice.correct .letter {
  background: var(--amcq-ok);
  color: var(--amcq-ok-on);
}

/* Wrong answer highlight */
.choice.wrong {
  background: var(--amcq-bad-bg);
  border-color: var(--amcq-bad);
}

.choice.wrong .letter {
  background: var(--amcq-bad);
  color: var(--amcq-bad-on);
}

/* Feedback text below choices */
.feedback {
  font-size: 15px;
  font-weight: 500;
  min-height: 24px;
  margin-top: 8px;
}

.feedback.correct-msg { color: var(--amcq-ok); }
.feedback.wrong-msg   { color: var(--amcq-bad); }

/* ── Explanation (back side) ──────────────────────────────── */
.explanation {
  margin-top: 20px;
  padding: 14px 16px;
  background: var(--amcq-surface);
  border-left: 3px solid var(--amcq-badge-fg);
  border-radius: 4px;
  font-size: 14px;
  color: var(--amcq-muted);
  line-height: 1.6;
}

.explanation-label {
  display: block;
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--amcq-badge-fg);
  margin-bottom: 6px;
}

/* ── Correct answer banner (back side) ───────────────────── */
.correct-banner {
  margin-top: 12px;
  padding: 10px 16px;
  background: var(--amcq-ok-bg);
  border: 1px solid var(--amcq-ok);
  border-radius: 8px;
  font-size: 15px;
  font-weight: 500;
  color: var(--amcq-ok);
}

/* ── Code blocks (```fenced```) ───────────────────────────── */
/* highlight.js atom-one-dark theme (inlined so it works offline). */
pre code.hljs{display:block;overflow-x:auto;padding:1em}
code.hljs{padding:3px 5px}
.hljs{color:#abb2bf;background:#282c34}
.hljs-comment,.hljs-quote{color:#5c6370;font-style:italic}
.hljs-doctag,.hljs-formula,.hljs-keyword{color:#c678dd}
.hljs-deletion,.hljs-name,.hljs-section,.hljs-selector-tag,.hljs-subst{color:#e06c75}
.hljs-literal{color:#56b6c2}
.hljs-addition,.hljs-attribute,.hljs-meta .hljs-string,.hljs-regexp,.hljs-string{color:#98c379}
.hljs-attr,.hljs-number,.hljs-selector-attr,.hljs-selector-class,.hljs-selector-pseudo,.hljs-template-variable,.hljs-type,.hljs-variable{color:#d19a66}
.hljs-bullet,.hljs-link,.hljs-meta,.hljs-selector-id,.hljs-symbol,.hljs-title{color:#61aeee}
.hljs-built_in,.hljs-class .hljs-title,.hljs-title.class_{color:#e6c07b}
.hljs-emphasis{font-style:italic}
.hljs-strong{font-weight:700}
.hljs-link{text-decoration:underline}

/* Our code-block container already carries base styling as an inline style
   (so it degrades gracefully on note types without highlight.js). These rules
   refine it once highlight.js has run. */
.amcq-code{max-width:100%}
.amcq-code code.hljs{padding:0;background:transparent;display:block}

/* Line numbers (highlightjs-line-numbers.js) */
.amcq-code .hljs-ln{border-collapse:collapse;width:100%}
.amcq-code .hljs-ln td{padding:0;border:0}
.amcq-code .hljs-ln-numbers{
  text-align:right;color:#5c6370;border-right:1px solid #3a3f4b;
  vertical-align:top;padding-right:10px !important;white-space:nowrap;
  user-select:none;-webkit-user-select:none;
}
.amcq-code .hljs-ln-code{padding-left:12px !important;vertical-align:top}
.amcq-code .hljs-ln-n:before{content:attr(data-line-number)}

/* Inline `code` */
.amcq-inline{
  background:#282c34;color:#e06c75;padding:2px 6px;border-radius:4px;
  font-family:'JetBrains Mono',Consolas,'Courier New',monospace;font-size:0.9em;
}
"""


# ---------------------------------------------------------------------------
# Note type creation and sync
# ---------------------------------------------------------------------------

# Template version — bump this number whenever you change FRONT_TEMPLATE,
# BACK_TEMPLATE, or CARD_CSS. The addon compares this against the version
# stored in the note type, and re-syncs the templates if they differ.
# This ensures users who already have the addon always get the latest templates
# after updating, without losing any of their cards.
TEMPLATE_VERSION = "1.4.0"


def _localized_template(template: str) -> str:
    """Resolve os marcadores %%AMCQ_*%% com o texto do idioma ativo.

    Os templates são strings de módulo, avaliadas uma vez no import, mas o texto
    que o estudante lê no card tem de acompanhar o idioma escolhido. Os `{{...}}`
    do Anki já significam campos, daí os marcadores usarem `%%`.
    """
    replacements = {
        "%%AMCQ_CORRECT%%": _t("card_correct"),
        "%%AMCQ_WRONG%%": _t("card_wrong"),
        "%%AMCQ_BANNER%%": _t("card_banner"),
        "%%AMCQ_EXPLLABEL%%": _t("card_explanation_label"),
    }
    for token, value in replacements.items():
        template = template.replace(token, value.replace('"', "'"))
    return template


def _template_version() -> str:
    """A versão inclui o idioma para que trocá-lo re-sincronize os cards."""
    return "%s-%s" % (TEMPLATE_VERSION, get_lang())


def create_note_type():
    """
    Creates or updates the Multiple Choice Quiz note type.

    First install  → creates the note type from scratch with all fields and templates.
    Existing install → checks the stored template version. If the code has a newer
                       version, updates the front template, back template, and CSS
                       in place. Cards and their reviews are never affected.
    """

    col = mw.col

    existing = col.models.by_name(NOTE_TYPE_NAME)
    front = _localized_template(FRONT_TEMPLATE)
    back = _localized_template(BACK_TEMPLATE)

    if not existing:
        # ── First install: build the note type from scratch ──────────────
        model = col.models.new(NOTE_TYPE_NAME)

        for field_name in FIELDS:
            field = col.models.new_field(field_name)
            col.models.add_field(model, field)

        template = col.models.new_template("Card 1")
        template["qfmt"] = front
        template["afmt"] = back
        model["css"] = CARD_CSS

        # Store the current template version inside the note type so future
        # runs can detect whether an update is needed.
        model["vers"] = [_template_version()]

        col.models.add_template(model, template)
        col.models.add(model)
        col.models.save(model)

    else:
        # ── Existing install: sync templates if version changed ───────────
        stored_version = (existing.get("vers") or ["0"])[0]

        if stored_version == _template_version():
            return  # Already up to date — nothing to do

        # Update the front template, back template, and CSS.
        # The "tmpls" key holds the list of card templates inside the model.
        # We only have one template ("Card 1"), so we update index 0.
        existing["tmpls"][0]["qfmt"] = front
        existing["tmpls"][0]["afmt"] = back
        existing["css"] = CARD_CSS
        existing["vers"] = [_template_version()]

        col.models.save(existing)


def _resync_note_type() -> None:
    """Re-grava os templates depois de o idioma mudar, sem interromper o utilizador.

    Trocar de idioma tem de mudar também o que o card diz durante a revisão; se
    a coleção não deixar escrever agora, o arranque seguinte trata disso.
    """
    try:
        create_note_type()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Tag chip editor
# ---------------------------------------------------------------------------


class _TagChipEditor(QWidget):
    """Chip-style tag editor matching Anki's native Add dialog behaviour."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tags: list = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(3)

        # chips row (horizontally scrollable, fixed height)
        self._chip_container = QWidget()
        self._chip_layout = QHBoxLayout(self._chip_container)
        self._chip_layout.setContentsMargins(2, 2, 2, 2)
        self._chip_layout.setSpacing(4)
        self._chip_layout.addStretch()

        chip_scroll = QScrollArea()
        chip_scroll.setWidget(self._chip_container)
        chip_scroll.setWidgetResizable(True)
        chip_scroll.setFixedHeight(36)
        chip_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        chip_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        chip_scroll.setFrameShape(QFrame.Shape.NoFrame)

        self._input = TagEdit(self)
        self._input.setPlaceholderText(_t("tag_placeholder"))
        self._input.editingFinished.connect(self._commit_input)
        self._input.installEventFilter(self)

        outer.addWidget(chip_scroll)
        outer.addWidget(self._input)

    def eventFilter(self, obj, event) -> bool:
        if obj is self._input and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._commit_input()
                return True  # consume — don't let Enter trigger the Import button
        return super().eventFilter(obj, event)

    def setCol(self, col) -> None:
        self._input.setCol(col)

    def _commit_input(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        for tag in mw.col.tags.split(text):
            if tag and tag not in self._tags:
                self._tags.append(tag)
        self._input.clear()
        self._rebuild()

    def _rebuild(self) -> None:
        while self._chip_layout.count() > 1:
            item = self._chip_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for tag in self._tags:
            frame = QFrame()
            frame.setStyleSheet(
                "QFrame { background: #3a6bc4; border-radius: 4px; }"
            )
            row = QHBoxLayout(frame)
            row.setContentsMargins(7, 2, 3, 2)
            row.setSpacing(3)
            lbl = QLabel(tag)
            lbl.setStyleSheet(
                "color: white; font-size: 12px; background: transparent;"
            )
            del_btn = QPushButton()
            del_btn.setIcon(
                QApplication.style().standardIcon(
                    QStyle.StandardPixmap.SP_TitleBarCloseButton
                )
            )
            del_btn.setFixedSize(16, 16)
            del_btn.setStyleSheet("background: transparent; border: none;")
            del_btn.clicked.connect(lambda _, t=tag: self._remove(t))
            row.addWidget(lbl)
            row.addWidget(del_btn)
            self._chip_layout.insertWidget(
                self._chip_layout.count() - 1, frame)

    def _remove(self, tag: str) -> None:
        self._tags = [t for t in self._tags if t != tag]
        self._rebuild()

    def set_tags(self, tags: list) -> None:
        self._tags = list(tags)
        self._rebuild()

    def get_tags(self) -> list:
        result = list(self._tags)
        text = self._input.text().strip()
        if text:
            for tag in mw.col.tags.split(text):
                if tag and tag not in result:
                    result.append(tag)
        return result


# ---------------------------------------------------------------------------
# Importer UI
# ---------------------------------------------------------------------------


class ImporterDialog(QDialog):
    """
    Dialog with two tabs — Multiple Choice and Cloze — for importing
    NotebookLM text into Anki.
    """

    _INSTRUCTION_STYLE = (
        "background: palette(mid);"
        "border-radius: 6px;"
        "padding: 10px;"
        "font-size: 12px;"
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_t("importer_title"))
        self.setMinimumWidth(560)
        self.setMinimumHeight(620)
        self._build_ui()
        self.tags_input.set_tags(self._load_tags())
        self._set_num_choices(self._load_num_choices())

    # ── Importer preferences persistence ──────────────────────────────────

    def _meta_path(self) -> str:
        import os
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "meta.json")

    def _load_meta_config(self) -> dict:
        import json
        import os
        path = self._meta_path()
        if os.path.isfile(path):
            try:
                return json.loads(open(path, encoding="utf-8-sig").read()).get("config", {})
            except Exception:
                pass
        return {}

    def _load_tags(self) -> list:
        return self._load_meta_config().get("importer_tags", [])

    def _load_num_choices(self) -> int:
        return _clamp_num_choices(
            self._load_meta_config().get("mc_num_choices", DEFAULT_NUM_CHOICES)
        )

    def _get_num_choices(self) -> int:
        data = self.mc_choices_combo.currentData()
        return _clamp_num_choices(data if data is not None else DEFAULT_NUM_CHOICES)

    def _set_num_choices(self, n: int) -> None:
        target = _clamp_num_choices(n)
        idx = self.mc_choices_combo.findData(target)
        if idx >= 0:
            self.mc_choices_combo.blockSignals(True)
            self.mc_choices_combo.setCurrentIndex(idx)
            self.mc_choices_combo.blockSignals(False)

    def _save_importer_prefs(self) -> None:
        import json
        import os
        path = self._meta_path()
        try:
            data: dict = {}
            if os.path.isfile(path):
                data = json.loads(open(path, encoding="utf-8").read())
            cfg = data.setdefault("config", {})
            cfg["importer_tags"] = self.tags_input.get_tags()
            cfg["mc_num_choices"] = self._get_num_choices()
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception:
            pass

    def closeEvent(self, event) -> None:
        self._save_importer_prefs()
        super().closeEvent(event)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        # ── Language toggle ───────────────────────────────────────────────
        lang_row = QHBoxLayout()
        lang_row.addStretch()
        for code in sorted(_STRINGS):
            disp = code.upper()
            lbl = QLabel(f"<b>{disp}</b>" if get_lang() == code else disp)
            lbl.setStyleSheet("color: #ccc; padding: 2px 8px; border: 1px solid #555; border-radius: 3px;")
            lbl.setCursor(Qt.CursorShape.PointingHandCursor)
            lbl.mousePressEvent = lambda _, c=code: self._switch_lang(c)
            lang_row.addWidget(lbl)
        layout.addLayout(lang_row)

        # ── Prompt copy buttons ───────────────────────────────────────────
        prompt_row = QHBoxLayout()
        choices_label = QLabel(_t("lbl_num_choices"))
        self.mc_choices_combo = QComboBox()
        for n in range(MIN_NOTE_CHOICES, MAX_NOTE_CHOICES + 1):
            self.mc_choices_combo.addItem(str(n), userData=n)
        self.mc_choices_combo.setToolTip(_t("tooltip_num_choices"))
        self.mc_choices_combo.setFixedWidth(56)
        self.mc_choices_combo.currentIndexChanged.connect(
            lambda _: self._save_importer_prefs()
        )
        btn_copy_mc = QPushButton(_t("btn_prompt_mc"))
        btn_copy_mc.setToolTip(_t("tooltip_prompt_mc"))
        btn_copy_mc.clicked.connect(
            lambda: self._copy_to_clipboard(
                _prompt_mc(self._get_num_choices()),
                btn_copy_mc, "btn_prompt_mc", "btn_prompt_mc_copied")
        )
        btn_copy_cloze = QPushButton(_t("btn_prompt_cloze"))
        btn_copy_cloze.setToolTip(_t("tooltip_prompt_cloze"))
        btn_copy_cloze.clicked.connect(
            lambda: self._copy_to_clipboard(
                _prompt_cloze(), btn_copy_cloze, "btn_prompt_cloze", "btn_prompt_cloze_copied")
        )
        prompt_row.addWidget(choices_label)
        prompt_row.addWidget(self.mc_choices_combo)
        prompt_row.addWidget(btn_copy_mc, stretch=1)
        prompt_row.addWidget(btn_copy_cloze, stretch=1)
        layout.addLayout(prompt_row)

        # ── Tabs ──────────────────────────────────────────────────────────
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_mc_tab(), _t("tab_mc"))
        self.tabs.addTab(self._build_cloze_tab(), _t("tab_cloze"))
        layout.addWidget(self.tabs)

        # ── Deck selector (shared) ────────────────────────────────────────
        deck_row = QHBoxLayout()
        deck_label = QLabel(_t("lbl_deck"))
        deck_label.setFixedWidth(120)
        self.deck_combo = QComboBox()
        for name in sorted(mw.col.decks.all_names()):
            self.deck_combo.addItem(name)
        deck_row.addWidget(deck_label)
        deck_row.addWidget(self.deck_combo, stretch=1)
        layout.addLayout(deck_row)

        # ── Tags input (shared) ───────────────────────────────────────────
        tags_row = QHBoxLayout()
        tags_label = QLabel(_t("lbl_tags"))
        tags_label.setFixedWidth(120)
        self.tags_input = _TagChipEditor(self)
        self.tags_input.setCol(mw.col)
        tags_row.addWidget(tags_label)
        tags_row.addWidget(self.tags_input, stretch=1)
        layout.addLayout(tags_row)

        # ── Buttons (shared) ──────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(_t("btn_cancel"))
        cancel_btn.clicked.connect(self.reject)
        import_btn = QPushButton(_t("btn_import"))
        import_btn.setDefault(True)
        import_btn.clicked.connect(self._on_import)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(import_btn)
        layout.addLayout(btn_row)

    def _build_mc_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        layout.setContentsMargins(0, 12, 0, 0)
        instructions = QLabel(_t("mc_instructions"))
        instructions.setWordWrap(True)
        instructions.setStyleSheet(self._INSTRUCTION_STYLE)
        layout.addWidget(instructions)
        self.mc_input = QTextEdit()
        self.mc_input.setPlaceholderText(_t("mc_placeholder"))
        layout.addWidget(self.mc_input)

        self.mc_preview_label = QLabel(_t("lbl_preview"))
        layout.addWidget(self.mc_preview_label)
        self.mc_preview = QPlainTextEdit()
        self.mc_preview.setReadOnly(True)
        self.mc_preview.setFixedHeight(130)
        self.mc_input.textChanged.connect(self._update_mc_preview)
        layout.addWidget(self.mc_preview)
        return tab

    def _build_cloze_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        layout.setContentsMargins(0, 12, 0, 0)
        instructions = QLabel(_t("cloze_instructions"))
        instructions.setWordWrap(True)
        instructions.setStyleSheet(self._INSTRUCTION_STYLE)
        layout.addWidget(instructions)
        self.cloze_input = QTextEdit()
        self.cloze_input.setPlaceholderText(_t("cloze_placeholder"))
        layout.addWidget(self.cloze_input)

        self.cloze_preview_label = QLabel(_t("lbl_preview"))
        layout.addWidget(self.cloze_preview_label)
        self.cloze_preview = QPlainTextEdit()
        self.cloze_preview.setReadOnly(True)
        self.cloze_preview.setFixedHeight(130)
        self.cloze_input.textChanged.connect(self._update_cloze_preview)
        layout.addWidget(self.cloze_preview)
        return tab

    def _set_preview_count(self, label, n):
        """Mostra o número contado ao lado de 'Preview:' (só o rótulo quando 0)."""
        label.setText(_t("lbl_preview_count", n=n) if n else _t("lbl_preview"))

    def _update_mc_preview(self):
        raw = self.mc_input.toPlainText()
        if not raw.strip():
            self._set_preview_count(self.mc_preview_label, 0)
            self.mc_preview.setPlainText("")
            return

        questions, rejected = parse_questions_report(raw)
        self._set_preview_count(self.mc_preview_label, len(questions))

        lines = []
        for i, q in enumerate(questions, 1):
            n_choices = sum(
                1 for ch in _CHOICE_LETTERS
                if _has_visible_plain_text(q.get(ch, ""))
            )
            lines.append(
                f"{i}. {q.get('question', '')}  "
                f"({_t('preview_choices_count', n=n_choices)})  →  {q.get('answer', '?')}"
            )

        # Dizer QUAL bloco falhou e porquê evita a preview vazia que não
        # explica nada — é o passo em que o estudante percebe o que corrigir.
        if rejected:
            first = rejected[0]
            reason = _t("reason_" + first.get("reason", "no_answer"))
            if questions:
                lines.append("")
            lines.append(_t("preview_ignored", n=len(rejected), reason=reason))
            lines.append(first.get("excerpt", "").strip())

        self.mc_preview.setPlainText("\n".join(lines))

    def _update_cloze_preview(self):
        cards = parse_cloze(self.cloze_input.toPlainText())
        self._set_preview_count(self.cloze_preview_label, len(cards))
        if not cards:
            if self.cloze_input.toPlainText().strip():
                self.cloze_preview.setPlainText(_t("preview_no_cloze"))
            else:
                self.cloze_preview.setPlainText("")
            return
        self.cloze_preview.setPlainText("\n\n".join(cards))

    def _get_tags(self) -> list:
        return self.tags_input.get_tags()

    def _is_duplicate_mc(self, question: str) -> bool:
        query = f'"note:{NOTE_TYPE_NAME}" "Question:{_escape_search(question)}"'
        try:
            return bool(mw.col.find_notes(query))
        except Exception:
            # If the search still trips on some character, don't lose the card:
            # treat as not-duplicate and let it be added.
            return False

    def _is_duplicate_cloze(self, card_text: str) -> bool:
        query = f'"note:Cloze" "Text:{_escape_search(card_text)}"'
        try:
            return bool(mw.col.find_notes(query))
        except Exception:
            return False

    def _copy_to_clipboard(self, text, btn, original_key, copied_key):
        QApplication.clipboard().setText(text)
        btn.setText(_t(copied_key))
        from aqt.qt import QTimer
        QTimer.singleShot(1500, lambda: btn.setText(_t(original_key)))

    def _switch_lang(self, lang: str) -> None:
        _set_lang(lang)
        self._save_importer_prefs()
        _resync_note_type()
        self.close()
        _open_importer()

    def _on_import(self):
        if self.tabs.currentIndex() == 0:
            self._import_mc()
        else:
            self._import_cloze()

    def _import_mc(self):
        from aqt.utils import showWarning, showInfo
        raw_text = self.mc_input.toPlainText().strip()
        if not raw_text:
            showWarning(_t("warn_no_text"))
            return

        questions = parse_questions(raw_text)
        if not questions:
            showWarning(_t("warn_no_questions"))
            return

        deck_name = self.deck_combo.currentText()
        tags = self._get_tags()
        tags_str = ", ".join(tags) if tags else _t("confirm_none")
        reply = QMessageBox.question(
            self, _t("confirm_import_title"),
            f"{_t('confirm_mc_body', n=len(questions))}<br>"
            f"{_t('confirm_deck_lbl')} <b>{deck_name}</b><br>"
            f"{_t('confirm_tags_lbl')} <b>{tags_str}</b><br><br>"
            f"{_t('confirm_proceed')}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        deck_id = mw.col.decks.id(deck_name)
        mw.col.decks.select(deck_id)

        model = mw.col.models.by_name(NOTE_TYPE_NAME)
        if not model:
            showWarning(_t("warn_no_note_type"))
            return

        created = 0
        skipped = 0
        errors = 0
        oversized = 0
        for q in questions:
            # O parser lê até 10 alternativas, mas o tipo de nota só tem campos
            # A–E. Criar o card à mesma perderia alternativas e, se a resposta
            # certa fosse uma delas, ficaria impossível de acertar.
            if any(q.get(letter) for letter in "FGHIJ"):
                oversized += 1
                continue
            # Any single malformed card (e.g. odd code snippet) is skipped and
            # counted instead of aborting the whole import.
            try:
                question = _render_content(q.get("question", ""))
                if self._is_duplicate_mc(question):
                    skipped += 1
                    continue
                note = mw.col.new_note(model)
                note["Question"] = question
                for letter in "ABCDE":
                    raw_choice = q.get(letter, "")
                    note[letter] = (
                        _render_content(raw_choice)
                        if _has_visible_plain_text(raw_choice)
                        else ""
                    )
                note["Answer"] = q.get("answer", "")
                note["Explanation"] = _render_content(q.get("explanation", ""))
                note.note_type()["did"] = deck_id
                note.tags = self._get_tags()
                mw.col.add_note(note, deck_id)
                created += 1
            except Exception:
                errors += 1
                continue

        mw.reset()
        msg = _t("success_mc", created=created, deck=deck_name)
        if skipped:
            msg += _t("success_skipped", skipped=skipped)
        if oversized:
            msg += _t("success_oversized", n=oversized)
        if errors:
            msg += _t("success_errors", errors=errors)
        showInfo(msg)
        self.accept()

    def _import_cloze(self):
        from aqt.utils import showWarning, showInfo
        raw_text = self.cloze_input.toPlainText().strip()
        if not raw_text:
            showWarning(_t("warn_no_text"))
            return

        cards = parse_cloze(raw_text)
        if not cards:
            showWarning(_t("warn_no_cloze"))
            return

        # Find the native Cloze note type (model type == 1)
        cloze_model = next(
            (m for m in mw.col.models.all() if m["type"] == 1), None
        )
        if not cloze_model:
            showWarning(_t("warn_no_cloze_type"))
            return

        deck_name = self.deck_combo.currentText()
        tags = self._get_tags()
        tags_str = ", ".join(tags) if tags else _t("confirm_none")
        reply = QMessageBox.question(
            self, _t("confirm_import_title"),
            f"{_t('confirm_cloze_body', n=len(cards))}<br>"
            f"{_t('confirm_deck_lbl')} <b>{deck_name}</b><br>"
            f"{_t('confirm_tags_lbl')} <b>{tags_str}</b><br><br>"
            f"{_t('confirm_proceed')}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        deck_id = mw.col.decks.id(deck_name)
        mw.col.decks.select(deck_id)

        created = 0
        skipped = 0
        errors = 0
        for card_text in cards:
            # Any single malformed card (e.g. odd code snippet) is skipped and
            # counted instead of aborting the whole import.
            try:
                # Escape HTML so tags like <tr> are displayed literally, not
                # stripped, and turn ```fenced``` code into <pre><code> blocks.
                # Cloze markers {{cN::...}} are left intact (not HTML-special).
                # Dedup on the rendered form to match what is stored.
                safe_text = _render_content(card_text)
                if self._is_duplicate_cloze(safe_text):
                    skipped += 1
                    continue
                note = mw.col.new_note(cloze_model)
                note.fields[0] = safe_text
                note.note_type()["did"] = deck_id
                note.tags = self._get_tags()
                mw.col.add_note(note, deck_id)
                created += 1
            except Exception:
                errors += 1
                continue

        mw.reset()
        msg = _t("success_cloze", created=created, deck=deck_name)
        if skipped:
            msg += _t("success_skipped", skipped=skipped)
        if errors:
            msg += _t("success_errors", errors=errors)
        showInfo(msg)
        self.accept()


# ---------------------------------------------------------------------------
# Obsidian Exporter UI
# ---------------------------------------------------------------------------

_OBS_DEFAULT_FILENAME = "{{title}}.md"
_OBS_DEFAULT_CONTENT = "{{cards}}"

# (label, internal key) — order matches Obsidian's property type list
_PROP_TYPES = [
    ("Ab  Text",      "text"),
    ("≡   List",      "list"),
    ("#   Number",    "number"),
    ("☑   Checkbox",  "checkbox"),
    ("📅  Date",      "date"),
    ("⏰  Datetime",  "datetime"),
]

_OBS_DEFAULT_PROP_ROWS = [
    ["tags",      "{{tags}}",  "list"],
    ["created",   "{{date}}",  "date"],
    ["anki-deck", "{{deck}}",  "text"],
]

_OBS_DEFAULT_TEMPLATES = [
    {
        "name": "Default",
        "filename": _OBS_DEFAULT_FILENAME,
        "prop_rows": _OBS_DEFAULT_PROP_ROWS,
        "content": _OBS_DEFAULT_CONTENT,
    }
]


class _PropertyRow(QWidget):
    """A single key/value row in the properties editor."""

    def __init__(self, key: str = "", value: str = "", ptype: str = "text",
                 known_props: dict | None = None, parent=None):
        super().__init__(parent)
        self._known_props: dict = known_props or {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(6)

        self.type_combo = QComboBox()
        self.type_combo.setFixedWidth(110)
        for label, data in _PROP_TYPES:
            self.type_combo.addItem(label, userData=data)
        for i, (_, data) in enumerate(_PROP_TYPES):
            if data == ptype:
                self.type_combo.setCurrentIndex(i)
                break

        self.key_combo = QComboBox()
        self.key_combo.setEditable(True)
        self.key_combo.setFixedWidth(140)
        self.key_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.key_combo.lineEdit().setPlaceholderText(_t("prop_key_hint"))
        if self._known_props:
            self.key_combo.addItem("")
            for name in sorted(self._known_props.keys()):
                self.key_combo.addItem(name)
        self.key_combo.setCurrentText(key)
        self.key_combo.currentTextChanged.connect(self._on_key_changed)

        self.val_edit = QLineEdit(value)
        self.val_edit.setPlaceholderText(_t("prop_val_hint"))

        self.del_btn = QPushButton()
        self.del_btn.setFixedSize(26, 26)
        self.del_btn.setIcon(
            QApplication.style().standardIcon(QStyle.StandardPixmap.SP_TrashIcon)
        )
        self.del_btn.setStyleSheet("background: transparent; border: none;")
        self.del_btn.setToolTip("Remover propriedade")

        layout.addWidget(self.type_combo)
        layout.addWidget(self.key_combo)
        layout.addWidget(self.val_edit, stretch=1)
        layout.addWidget(self.del_btn)

    def _on_key_changed(self, text: str) -> None:
        if text in self._known_props:
            ptype = self._known_props[text]
            for i, (_, data) in enumerate(_PROP_TYPES):
                if data == ptype:
                    self.type_combo.setCurrentIndex(i)
                    return

    def ptype(self) -> str:
        return self.type_combo.currentData()

    def key(self) -> str:
        return self.key_combo.currentText().strip()


class ObsidianExporterDialog(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_t("exporter_title"))
        self.setMinimumWidth(580)
        self.setMinimumHeight(600)
        self._mc_notes: list = []
        self._cloze_notes: list = []
        self._all_tags: list = []
        self._cfg = self._load_config()
        self._build_ui()

    # ── Config ───────────────────────────────────────────────────────────────

    def _meta_path(self) -> str:
        import os
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "meta.json")

    def _load_config(self) -> dict:
        import json
        import os
        raw: dict = {}
        path = self._meta_path()
        if os.path.isfile(path):
            try:
                raw = json.loads(
                    open(path, encoding="utf-8-sig").read()).get("config", {})
            except Exception:
                pass
        # Migrate old single-template format to the new templates list
        if "obs_prop_rows" in raw and "obs_templates" not in raw:
            raw["obs_templates"] = [{
                "name": "Default",
                "filename": raw.pop("obs_template_filename", _OBS_DEFAULT_FILENAME),
                "prop_rows": raw.pop("obs_prop_rows", _OBS_DEFAULT_PROP_ROWS),
                "content": raw.pop("obs_template_content", _OBS_DEFAULT_CONTENT),
            }]
            raw.setdefault("obs_active_template", "Default")
        defaults = {
            "obsidian_vault_path": "",
            "obsidian_last_folder": "",
            "obs_templates": list(_OBS_DEFAULT_TEMPLATES),
            "obs_active_template": _OBS_DEFAULT_TEMPLATES[0]["name"],
            "obs_tmpl_deck_link": {},
            "obs_known_properties": {},
        }
        return {**defaults, **raw}

    def _save_config(self) -> None:
        import json
        import os
        from aqt.utils import showWarning
        path = self._meta_path()
        try:
            data: dict = {}
            if os.path.isfile(path):
                data = json.loads(open(path, encoding="utf-8").read())
            data["config"] = self._cfg
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception as e:
            showWarning(_t("warn_config_save", e=e))

    # ── UI build ─────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        # ── Language toggle ───────────────────────────────────────────────
        lang_row = QHBoxLayout()
        lang_row.addStretch()
        for code in sorted(_STRINGS):
            disp = code.upper()
            lbl = QLabel(f"<b>{disp}</b>" if get_lang() == code else disp)
            lbl.setStyleSheet("color: #ccc; padding: 2px 8px; border: 1px solid #555; border-radius: 3px;")
            lbl.setCursor(Qt.CursorShape.PointingHandCursor)
            lbl.mousePressEvent = lambda _, c=code: self._switch_lang(c)
            lang_row.addWidget(lbl)
        layout.addLayout(lang_row)

        tabs = QTabWidget()
        tabs.addTab(self._build_export_tab(), _t("tab_export"))
        tabs.addTab(self._build_template_tab(), _t("tab_model"))
        layout.addWidget(tabs)

    def _switch_lang(self, lang: str) -> None:
        _set_lang(lang)
        self._save_active_to_config()
        self._save_config()
        _resync_note_type()
        self.close()
        _open_obsidian_exporter()

    def _build_export_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        # Template selector (mirrors Modelo tab)
        tmpl_row = QHBoxLayout()
        tmpl_label = QLabel(_t("lbl_template"))
        tmpl_label.setFixedWidth(120)
        self.export_tmpl_combo = QComboBox()
        for t in self._cfg.get("obs_templates", _OBS_DEFAULT_TEMPLATES):
            self.export_tmpl_combo.addItem(t["name"])
        active = self._cfg.get("obs_active_template",
                               _OBS_DEFAULT_TEMPLATES[0]["name"])
        idx = self.export_tmpl_combo.findText(active)
        self.export_tmpl_combo.setCurrentIndex(max(0, idx))
        self.export_tmpl_combo.currentIndexChanged.connect(
            self._on_export_tmpl_selected)
        tmpl_row.addWidget(tmpl_label)
        tmpl_row.addWidget(self.export_tmpl_combo, stretch=1)
        layout.addLayout(tmpl_row)

        # Deck selector
        deck_row = QHBoxLayout()
        deck_label = QLabel(_t("lbl_source_deck"))
        deck_label.setFixedWidth(120)
        self.deck_combo = QComboBox()
        for name in sorted(mw.col.decks.all_names()):
            self.deck_combo.addItem(name)
        self.deck_combo.currentTextChanged.connect(self._load_deck_cards)
        self.deck_combo.currentTextChanged.connect(self._on_deck_changed)
        deck_row.addWidget(deck_label)
        deck_row.addWidget(self.deck_combo, stretch=1)
        layout.addLayout(deck_row)

        # Card preview list
        self.cards_label = QLabel(_t("lbl_cards"))
        layout.addWidget(self.cards_label)
        self.card_list = QListWidget()
        self.card_list.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.card_list.setFixedHeight(120)
        layout.addWidget(self.card_list)

        # Vault path
        vault_row = QHBoxLayout()
        vault_label = QLabel(_t("lbl_vault"))
        vault_label.setFixedWidth(120)
        self.vault_edit = QLineEdit()
        self.vault_edit.setReadOnly(True)
        self.vault_edit.setPlaceholderText(_t("vault_hint"))
        self.vault_edit.setText(self._cfg.get("obsidian_vault_path", ""))
        btn_vault = QPushButton(_t("btn_browse"))
        btn_vault.clicked.connect(self._on_browse_vault)
        vault_row.addWidget(vault_label)
        vault_row.addWidget(self.vault_edit, stretch=1)
        vault_row.addWidget(btn_vault)
        layout.addLayout(vault_row)

        # Output folder
        folder_row = QHBoxLayout()
        folder_label = QLabel(_t("lbl_output"))
        folder_label.setFixedWidth(120)
        self.folder_edit = QLineEdit()
        self.folder_edit.setPlaceholderText(_t("output_hint"))
        self.folder_edit.setText(self._cfg.get("obsidian_last_folder", ""))
        btn_folder = QPushButton(_t("btn_browse"))
        btn_folder.clicked.connect(self._on_browse_output_folder)
        folder_row.addWidget(folder_label)
        folder_row.addWidget(self.folder_edit, stretch=1)
        folder_row.addWidget(btn_folder)
        layout.addLayout(folder_row)

        # Note title
        title_row = QHBoxLayout()
        title_label = QLabel(_t("lbl_note_title"))
        title_label.setFixedWidth(120)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText(_t("title_hint"))
        title_row.addWidget(title_label)
        title_row.addWidget(self.title_edit, stretch=1)
        layout.addLayout(title_row)

        layout.addStretch()

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(_t("btn_cancel_exp"))
        cancel_btn.clicked.connect(self.reject)
        export_btn = QPushButton(_t("btn_export"))
        export_btn.setDefault(True)
        export_btn.clicked.connect(self._on_export)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(export_btn)
        layout.addLayout(btn_row)

        self._load_deck_cards(self.deck_combo.currentText())
        return tab

    def _build_template_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        # ── Template selector row ─────────────────────────────────────────────
        tmpl_row = QHBoxLayout()
        tmpl_row.addWidget(QLabel(_t("lbl_template")))
        self.tmpl_combo = QComboBox()
        self.tmpl_combo.setMinimumWidth(140)
        for t in self._cfg.get("obs_templates", _OBS_DEFAULT_TEMPLATES):
            self.tmpl_combo.addItem(t["name"])
        active = self._cfg.get("obs_active_template",
                               _OBS_DEFAULT_TEMPLATES[0]["name"])
        idx = self.tmpl_combo.findText(active)
        self.tmpl_combo.setCurrentIndex(max(0, idx))

        btn_new = QPushButton(_t("btn_new"))
        btn_dup = QPushButton(_t("btn_duplicate"))
        btn_del = QPushButton(_t("btn_delete"))
        btn_save = QPushButton(_t("btn_save"))

        tmpl_row.addWidget(self.tmpl_combo, stretch=1)
        tmpl_row.addWidget(btn_new)
        tmpl_row.addWidget(btn_dup)
        tmpl_row.addWidget(btn_del)
        tmpl_row.addWidget(btn_save)
        layout.addLayout(tmpl_row)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #444;")
        layout.addWidget(sep)

        # ── Filename ──────────────────────────────────────────────────────────
        fn_row = QHBoxLayout()
        fn_label = QLabel(_t("lbl_filename"))
        fn_label.setFixedWidth(140)
        self.filename_edit = QLineEdit()
        fn_row.addWidget(fn_label)
        fn_row.addWidget(self.filename_edit, stretch=1)
        layout.addLayout(fn_row)

        vars_hint = QLabel(_t("lbl_vars"))
        vars_hint.setStyleSheet("color: gray; font-size: 11px;")
        vars_hint.setWordWrap(True)
        layout.addWidget(vars_hint)

        # ── Properties ────────────────────────────────────────────────────────
        # Column headers
        col_header = QHBoxLayout()
        col_header.setContentsMargins(0, 0, 0, 0)
        col_header.setSpacing(6)
        lbl_type = QLabel(_t("col_type"))
        lbl_type.setFixedWidth(110)
        lbl_type.setStyleSheet("color: #888; font-size: 11px;")
        lbl_key = QLabel(_t("col_property"))
        lbl_key.setFixedWidth(120)
        lbl_key.setStyleSheet("color: #888; font-size: 11px;")
        lbl_val = QLabel(_t("col_value"))
        lbl_val.setStyleSheet("color: #888; font-size: 11px;")
        lbl_del_spacer = QLabel()
        lbl_del_spacer.setFixedWidth(26)
        col_header.addWidget(lbl_type)
        col_header.addWidget(lbl_key)
        col_header.addWidget(lbl_val, stretch=1)
        col_header.addWidget(lbl_del_spacer)
        layout.addLayout(col_header)

        self._props_container = QWidget()
        self._props_layout = QVBoxLayout(self._props_container)
        self._props_layout.setContentsMargins(0, 0, 0, 0)
        self._props_layout.setSpacing(2)
        self._prop_rows: list = []

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._props_container)
        scroll.setFixedHeight(130)
        scroll.setFrameShape(scroll.Shape.StyledPanel)
        layout.addWidget(scroll)

        prop_actions = QHBoxLayout()
        add_prop_btn = QPushButton(_t("btn_add_prop"))
        add_prop_btn.setFlat(True)
        add_prop_btn.setStyleSheet(
            "color: #6c9; text-align: left; padding: 2px 0;")
        add_prop_btn.clicked.connect(lambda: self._add_property_row())
        import_prop_btn = QPushButton(_t("btn_import_obs"))
        import_prop_btn.setFlat(True)
        import_prop_btn.setStyleSheet(
            "color: #69c; text-align: left; padding: 2px 0;")
        import_prop_btn.clicked.connect(self._on_import_obsidian_properties)
        prop_actions.addWidget(add_prop_btn)
        prop_actions.addStretch()
        prop_actions.addWidget(import_prop_btn)
        layout.addLayout(prop_actions)

        # ── Content ───────────────────────────────────────────────────────────
        layout.addWidget(QLabel(_t("lbl_content")))
        self.content_edit = QTextEdit()
        layout.addWidget(self.content_edit, stretch=1)

        # ── Bottom row ────────────────────────────────────────────────────────
        bottom_row = QHBoxLayout()
        bottom_row.addStretch()
        reset_btn = QPushButton(_t("btn_reset"))
        bottom_row.addWidget(reset_btn)
        layout.addLayout(bottom_row)

        # ── Load active template & wire signals ───────────────────────────────
        self._load_template_into_ui(self._get_active_template())
        self.tmpl_combo.currentIndexChanged.connect(self._on_template_selected)
        btn_new.clicked.connect(self._on_new_template)
        btn_dup.clicked.connect(self._on_duplicate_template)
        btn_del.clicked.connect(self._on_delete_template)
        btn_save.clicked.connect(self._on_save_template)
        reset_btn.clicked.connect(self._on_reset_template)

        return tab

    # ── Deck loading ─────────────────────────────────────────────────────────

    def _load_deck_cards(self, deck_name: str = "") -> None:
        if not deck_name:
            deck_name = self.deck_combo.currentText()
        self.card_list.clear()
        self._mc_notes = []
        self._cloze_notes = []
        tag_set: set = set()

        note_ids = mw.col.find_notes(f'"deck:{deck_name}"')
        counter = 0
        for nid in note_ids:
            note = mw.col.get_note(nid)
            for tag in note.tags:
                tag_set.add(tag)
            field_names = [f["name"] for f in note.note_type()["flds"]]
            counter += 1
            if "Question" in field_names:
                q = {
                    "question": note["Question"],
                    "A": note["A"], "B": note["B"],
                    "C": note["C"], "D": note["D"],
                    "E": note["E"],
                    "answer": note["Answer"],
                    "explanation": note["Explanation"],
                }
                self._mc_notes.append(q)
                self.card_list.addItem(
                    f"{counter}) MC: {note['Question'][:60]}  → {note['Answer']}")
            else:
                text = note.fields[0]
                self._cloze_notes.append(text)
                self.card_list.addItem(f"{counter}) Cloze: {text[:65]}")

        self._all_tags = list(tag_set)
        mc_count = len(self._mc_notes)
        cloze_count = len(self._cloze_notes)
        total = mc_count + cloze_count
        if total:
            summary = _t("cards_summary", total=total, mc=mc_count, cloze=cloze_count)
        else:
            summary = _t("no_cards")
        self.cards_label.setText(f"{_t('lbl_cards')} {summary}")

    # ── Browse handlers ──────────────────────────────────────────────────────

    def _on_browse_vault(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, _t("dlg_vault_title"),
            self._cfg.get("obsidian_vault_path", ""))
        if path:
            self.vault_edit.setText(path)
            self._cfg["obsidian_vault_path"] = path
            self._save_config()

    def _on_browse_output_folder(self) -> None:
        start = self._cfg.get("obsidian_vault_path", "") or ""
        path = QFileDialog.getExistingDirectory(
            self, _t("dlg_folder_title"), start)
        if path:
            import os
            vault = self._cfg.get("obsidian_vault_path", "")
            try:
                rel = os.path.relpath(path, vault) if vault else path
            except ValueError:
                rel = path
            self.folder_edit.setText(rel)

    # ── Quick fields ─────────────────────────────────────────────────────────

    def _on_export_tmpl_selected(self, index: int) -> None:
        templates = self._get_templates()
        if not (0 <= index < len(templates)):
            return
        new_tmpl = templates[index]
        new_name = new_tmpl["name"]
        self._cfg["obs_active_template"] = new_name
        # Sync Modelo tab combo without triggering its signal
        if hasattr(self, "tmpl_combo"):
            self.tmpl_combo.blockSignals(True)
            self.tmpl_combo.setCurrentIndex(index)
            self.tmpl_combo.blockSignals(False)
        # Auto-link: restore saved deck for this template
        saved_deck = self._cfg.get("obs_tmpl_deck_link", {}).get(new_name)
        if saved_deck and hasattr(self, "deck_combo"):
            deck_idx = self.deck_combo.findText(saved_deck)
            if deck_idx >= 0:
                self.deck_combo.setCurrentIndex(deck_idx)
        self._save_config()

    def _on_deck_changed(self, deck_name: str) -> None:
        tmpl_name = self._cfg.get("obs_active_template", "")
        if tmpl_name:
            self._cfg.setdefault("obs_tmpl_deck_link", {})[
                tmpl_name] = deck_name

    # ── Obsidian property import ─────────────────────────────────────────────

    _OBS_TYPE_MAP = {
        "text":      "text",
        "multitext": "list",
        "tags":      "list",
        "number":    "number",
        "checkbox":  "checkbox",
        "date":      "date",
        "datetime":  "datetime",
    }

    def _on_import_obsidian_properties(self) -> None:
        import json
        import os
        from aqt.utils import showWarning, showInfo

        vault = self._cfg.get("obsidian_vault_path", "").strip()
        if not vault or not os.path.isdir(vault):
            showWarning(_t("warn_no_vault_props"))
            return

        types_path = os.path.join(vault, ".obsidian", "types.json")
        if not os.path.isfile(types_path):
            showWarning(_t("warn_types_not_found", path=types_path))
            return

        try:
            with open(types_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            showWarning(_t("warn_types_error", e=e))
            return

        types_dict: dict = data.get("types", {})
        if not types_dict:
            showWarning(_t("warn_no_properties"))
            return

        # Save to config as {name: mapped_ptype} — not added as rows
        known: dict = {}
        for name, obs_type in types_dict.items():
            known[name] = self._OBS_TYPE_MAP.get(obs_type, "text")
        self._cfg["obs_known_properties"] = known
        self._save_config()

        # Reload existing rows so their dropdowns include the new options
        current = self._read_ui_as_template()
        self._load_template_into_ui(current)

        showInfo(_t("obs_props_imported", n=len(known)))

    # ── Property row helpers ─────────────────────────────────────────────────

    def _add_property_row(self, key: str = "", value: str = "", ptype: str = "text") -> None:
        known = self._cfg.get("obs_known_properties", {})
        row = _PropertyRow(key, value, ptype, known_props=known,
                           parent=self._props_container)
        row.del_btn.clicked.connect(lambda: self._remove_property_row(row))
        self._prop_rows.append(row)
        self._props_layout.addWidget(row)

    def _remove_property_row(self, row: "_PropertyRow") -> None:
        if row in self._prop_rows:
            self._prop_rows.remove(row)
        row.setParent(None)
        row.deleteLater()

    def _get_prop_rows_data(self) -> list:
        return [
            [r.key(), r.val_edit.text().strip(), r.ptype()]
            for r in self._prop_rows
            if r.key()
        ]

    # ── Template management ──────────────────────────────────────────────────

    def _get_templates(self) -> list:
        return self._cfg.setdefault("obs_templates", list(_OBS_DEFAULT_TEMPLATES))

    def _get_active_template(self) -> dict:
        templates = self._get_templates()
        name = self._cfg.get("obs_active_template", templates[0]["name"])
        for t in templates:
            if t["name"] == name:
                return t
        return templates[0]

    def _load_template_into_ui(self, tmpl: dict) -> None:
        self.filename_edit.setText(tmpl.get("filename", _OBS_DEFAULT_FILENAME))
        for row in list(self._prop_rows):
            self._remove_property_row(row)
        for row_data in tmpl.get("prop_rows", _OBS_DEFAULT_PROP_ROWS):
            key, val, *rest = row_data
            ptype = rest[0] if rest else "text"
            self._add_property_row(key, val, ptype)
        self.content_edit.setPlainText(
            tmpl.get("content", _OBS_DEFAULT_CONTENT))

    def _read_ui_as_template(self) -> dict:
        # Use obs_active_template as the name source — tmpl_combo.currentText() may
        # already reflect the NEW selection when this is called during a switch.
        name = self._cfg.get("obs_active_template",
                             self.tmpl_combo.currentText())
        return {
            "name": name,
            "filename": self.filename_edit.text().strip() or _OBS_DEFAULT_FILENAME,
            "prop_rows": self._get_prop_rows_data(),
            "content": self.content_edit.toPlainText(),
        }

    def _save_active_to_config(self) -> None:
        current = self._read_ui_as_template()
        templates = self._get_templates()
        name = self._cfg.get("obs_active_template", "")
        for i, t in enumerate(templates):
            if t["name"] == name:
                templates[i] = current
                break
        self._cfg["obs_templates"] = templates

    def _on_save_template(self) -> None:
        self._save_active_to_config()
        self._save_config()
        from aqt.utils import showInfo
        name = self._cfg.get("obs_active_template", "")
        showInfo(_t("template_saved", name=name))

    def _on_template_selected(self, index: int) -> None:
        self._save_active_to_config()
        templates = self._get_templates()
        if 0 <= index < len(templates):
            self._cfg["obs_active_template"] = templates[index]["name"]
            self._load_template_into_ui(templates[index])
            # Sync export combo
            self.export_tmpl_combo.blockSignals(True)
            self.export_tmpl_combo.setCurrentIndex(index)
            self.export_tmpl_combo.blockSignals(False)

            self._save_config()

    def _on_new_template(self) -> None:
        from aqt.utils import getText
        name, ok = getText(_t("dlg_new_tmpl_label"), title=_t("dlg_new_tmpl_title"))
        if not ok or not name.strip():
            return
        name = name.strip()
        if any(t["name"] == name for t in self._get_templates()):
            from aqt.utils import showWarning
            showWarning(_t("warn_tmpl_exists", name=name))
            return
        new_tmpl = {
            "name": name,
            "filename": _OBS_DEFAULT_FILENAME,
            "prop_rows": [list(r) for r in _OBS_DEFAULT_PROP_ROWS],
            "content": _OBS_DEFAULT_CONTENT,
        }
        self._get_templates().append(new_tmpl)
        self._cfg["obs_active_template"] = name
        for combo in (self.tmpl_combo, self.export_tmpl_combo):
            combo.blockSignals(True)
            combo.addItem(name)
            combo.setCurrentIndex(combo.count() - 1)
            combo.blockSignals(False)
        self._load_template_into_ui(new_tmpl)
        self._save_config()

    def _on_duplicate_template(self) -> None:
        from aqt.utils import getText
        current = self._read_ui_as_template()
        suggested = f"Cópia de {current['name']}"
        name, ok = getText(_t("dlg_dup_tmpl_label"),
                           default=suggested, title=_t("dlg_dup_tmpl_title"))
        if not ok or not name.strip():
            return
        name = name.strip()
        if any(t["name"] == name for t in self._get_templates()):
            from aqt.utils import showWarning
            showWarning(_t("warn_tmpl_exists", name=name))
            return
        dup = {**current, "name": name}
        self._get_templates().append(dup)
        self._cfg["obs_active_template"] = name
        for combo in (self.tmpl_combo, self.export_tmpl_combo):
            combo.blockSignals(True)
            combo.addItem(name)
            combo.setCurrentIndex(combo.count() - 1)
            combo.blockSignals(False)
        self._load_template_into_ui(dup)
        self._save_config()

    def _on_delete_template(self) -> None:
        templates = self._get_templates()
        if len(templates) <= 1:
            from aqt.utils import showWarning
            showWarning(_t("warn_last_tmpl"))
            return
        name = self.tmpl_combo.currentText()
        reply = QMessageBox.question(
            self, _t("dlg_del_tmpl_title"),
            _t("dlg_del_tmpl_body", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        idx = self.tmpl_combo.currentIndex()
        self._cfg["obs_templates"] = [
            t for t in templates if t["name"] != name]
        new_idx = max(0, idx - 1)
        self._cfg["obs_active_template"] = self._get_templates()[
            new_idx]["name"]
        for combo in (self.tmpl_combo, self.export_tmpl_combo):
            combo.blockSignals(True)
            combo.removeItem(idx)
            combo.setCurrentIndex(new_idx)
            combo.blockSignals(False)
        self._load_template_into_ui(self._get_templates()[new_idx])
        self._save_config()

    def _on_reset_template(self) -> None:
        self._load_template_into_ui({
            "filename": _OBS_DEFAULT_FILENAME,
            "prop_rows": _OBS_DEFAULT_PROP_ROWS,
            "content": _OBS_DEFAULT_CONTENT,
        })

    # ── Export ───────────────────────────────────────────────────────────────

    def closeEvent(self, event) -> None:
        self._save_active_to_config()
        self._save_config()
        super().closeEvent(event)

    def _on_export(self) -> None:
        import os
        from aqt.utils import showWarning, showInfo

        vault = self._cfg.get("obsidian_vault_path", "").strip()
        if not vault or not os.path.isdir(vault):
            showWarning(_t("warn_vault_missing"))
            return

        folder_rel = self.folder_edit.text().strip()
        output_dir = os.path.join(vault, folder_rel) if folder_rel else vault
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as e:
            showWarning(_t("warn_mkdir_failed", path=output_dir, e=e))
            return

        deck_name = self.deck_combo.currentText()
        title = self.title_edit.text().strip() or deck_name
        tmpl_fn = self.filename_edit.text().strip() or _OBS_DEFAULT_FILENAME
        tmpl_content = self.content_edit.toPlainText()

        # Render filename
        from datetime import date
        fn_vars = {
            "title": title, "date": date.today().isoformat(), "deck": deck_name
        }
        filename = _render_template(tmpl_fn, fn_vars)
        if not filename.endswith(".md"):
            filename += ".md"
        filepath = os.path.join(output_dir, filename)

        if os.path.exists(filepath):
            reply = QMessageBox.question(
                self, _t("confirm_overwrite_title"),
                _t("confirm_overwrite_body", filename=filename),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        obs_tags = _anki_tags_to_obsidian(self._all_tags)

        # Build properties YAML from structured rows
        from datetime import date as _date
        all_vars = {
            "title": title, "date": _date.today().isoformat(),
            "deck": deck_name,
            "tags": "\n".join(f"  - {t}" for t in obs_tags),
        }
        yaml_lines = []
        for key, val_tmpl, ptype in self._get_prop_rows_data():
            rendered = _render_template(val_tmpl, all_vars)
            if ptype == "list":
                yaml_lines.append(f"{key}:")
                if "\n" in rendered:
                    yaml_lines.append(rendered)
                else:
                    for item in (v.strip() for v in rendered.split(",") if v.strip()):
                        yaml_lines.append(f"  - {_yaml_quote(item)}")
            elif ptype == "checkbox":
                yaml_lines.append(
                    f"{key}: {'true' if rendered.lower() in ('true', 'yes', '1') else 'false'}")
            elif ptype in ("number", "date", "datetime"):
                yaml_lines.append(f"{key}: {rendered.strip().strip('\"\'')}")
            else:
                yaml_lines.append(f"{key}: {_yaml_quote(rendered)}")
        tmpl_props = "\n".join(yaml_lines)

        content = _build_obsidian_note(
            title=title, deck_name=deck_name, obs_tags=obs_tags,
            mc_notes=self._mc_notes, cloze_notes=self._cloze_notes,
            tmpl_properties=tmpl_props, tmpl_content=tmpl_content,
        )

        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
        except OSError as e:
            showWarning(_t("warn_write_failed", path=filepath, e=e))
            return

        self._cfg["obsidian_last_folder"] = folder_rel
        self._save_active_to_config()
        self._save_config()

        showInfo(_t("success_export", path=filepath))
        self.accept()


# ---------------------------------------------------------------------------
# Addon startup hook
# ---------------------------------------------------------------------------

def _ensure_media_assets():
    """Copy the bundled highlight.js assets into the collection's media folder.

    Card templates reference them as `_amcq_*.js`. Media file names must start
    with `_` so Anki's "check media" never deletes them as unused. Copies only
    when missing or a different size, so it's cheap to run on every startup.
    Never raises — highlighting is a nice-to-have, not worth blocking startup.
    """
    import os
    import shutil
    try:
        media_dir = mw.col.media.dir()
        vendor = os.path.join(os.path.dirname(__file__), "vendor")
        assets = [
            ("highlight.min.js", "_amcq_highlight.min.js"),
            ("highlightjs-line-numbers.min.js", "_amcq_highlight_ln.min.js"),
        ]
        for src_name, dst_name in assets:
            src = os.path.join(vendor, src_name)
            dst = os.path.join(media_dir, dst_name)
            if not os.path.exists(src):
                continue
            if (not os.path.exists(dst)
                    or os.path.getsize(dst) != os.path.getsize(src)):
                shutil.copyfile(src, dst)
    except Exception:
        pass


def on_main_window_ready():
    """
    Called by Anki once the main window and collection are fully loaded.
    Safe to access mw.col here.
    """
    # Corre em todo o arranque, mesmo para quem nunca abre o addon: uma falha
    # aqui não pode virar um traceback do Anki na cara do utilizador.
    try:
        create_note_type()
    except Exception as e:
        from aqt.utils import showWarning
        showWarning(_t("warn_notetype_failed", e=e))
    _ensure_media_assets()
    _register_menu()


def _register_menu():
    mw.form.menuTools.addAction(_t("importer_title")).triggered.connect(
        _open_importer)
    mw.form.menuTools.addAction(_t("exporter_title")).triggered.connect(
        _open_obsidian_exporter)


def _open_importer():
    ImporterDialog(parent=mw).exec()


def _open_obsidian_exporter():
    ObsidianExporterDialog(parent=mw).exec()


# Register our function to run after Anki finishes loading.
# gui_hooks.main_window_did_init fires once per session, after mw.col is ready.
gui_hooks.main_window_did_init.append(on_main_window_ready)
