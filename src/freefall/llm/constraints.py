"""GBNF constrained JSONL action grammar for llama-server.

Guarantees syntactically valid JSON Lines using ONLY real Freefall op names
(preventing small/older local models from hallucinating non-existent ops like
`right_click` or `double_click_id`, or emitting raw prose instead of JSONL).
"""

from __future__ import annotations

# Compact GBNF matching 1..6 newline-separated Freefall JSONL action objects.
# Deliberately kept tight and linear so llama.cpp grammar masking adds minimal overhead.
FREEFALL_ACTION_GBNF = r"""
root   ::= action ("\n" action){0,5} "\n"?

action ::= "{" ws "\"op\"" ws ":" ws op-body ws "}"

op-body ::=
    "\"click_id\""      ws "," ws "\"id\"" ws ":" ws integer opt-click-args
  | "\"type_id\""       ws "," ws "\"id\"" ws ":" ws integer ws "," ws "\"text\"" ws ":" ws string opt-type-args
  | "\"drag_id\""       ws "," ws "\"from\"" ws ":" ws integer ws "," ws "\"to\"" ws ":" ws integer
  | "\"replace_text\"" ws "," ws "\"find\"" ws ":" ws string ws "," ws "\"replace\"" ws ":" ws string opt-all
  | "\"open_app\""      ws "," ws "\"name\"" ws ":" ws string
  | "\"open_url\""      ws "," ws "\"url\"" ws ":" ws string opt-prefer-browser
  | "\"focus_window\""  ws "," ws "\"query\"" ws ":" ws string
  | "\"scroll\""        ws "," ws "\"direction\"" ws ":" ws ("\"down\"" | "\"up\"") opt-amount
  | "\"type\""          ws "," ws "\"text\"" ws ":" ws string opt-enter
  | "\"hotkey\""        ws "," ws "\"keys\"" ws ":" ws string
  | "\"key\""           ws "," ws "\"key\"" ws ":" ws string
  | "\"click\""         ws "," ws "\"x\"" ws ":" ws number ws "," ws "\"y\"" ws ":" ws number opt-click-args
  | "\"zoom\""          ws "," ws "\"x\"" ws ":" ws number ws "," ws "\"y\"" ws ":" ws number
  | "\"drag\""          ws "," ws "\"x1\"" ws ":" ws number ws "," ws "\"y1\"" ws ":" ws number ws "," ws "\"x2\"" ws ":" ws number ws "," ws "\"y2\"" ws ":" ws number opt-norm
  | "\"wait\""          ws "," ws "\"ms\"" ws ":" ws integer
  | "\"look\""          opt-reason
  | "\"think\""         ws "," ws "\"thought\"" ws ":" ws string
  | "\"lookup\""        ws "," ws "\"query\"" ws ":" ws string
  | "\"reply\""         ws "," ws "\"text\"" ws ":" ws string
  | "\"say\""           ws "," ws "\"text\"" ws ":" ws string
  | "\"ask\""           ws "," ws "\"question\"" ws ":" ws string
  | "\"done\""          opt-summary
  | "\"read_clipboard\""
  | "\"set_clipboard\"" ws "," ws "\"text\"" ws ":" ws string
  | "\"remember\""      ws "," ws "\"key\"" ws ":" ws string ws "," ws "\"value\"" ws ":" ws string
  | "\"annotate\""      ws "," ws "\"id\"" ws ":" ws integer opt-ann-args
  | "\"annotate\""      ws "," ws "\"x\"" ws ":" ws number ws "," ws "\"y\"" ws ":" ws number ws "," ws "\"w\"" ws ":" ws number ws "," ws "\"h\"" ws ":" ws number opt-ann-args

opt-click-args    ::= (ws "," ws ("\"button\"" ws ":" ws ("\"left\"" | "\"right\"" | "\"middle\"") | "\"clicks\"" ws ":" ws ("1" | "2") | "\"normalized\"" ws ":" ws boolean)){0,3}
opt-type-args     ::= (ws "," ws ("\"enter\"" ws ":" ws boolean | "\"clear\"" ws ":" ws boolean)){0,2}
opt-prefer-browser ::= (ws "," ws "\"prefer_browser\"" ws ":" ws string)?
opt-amount        ::= (ws "," ws "\"amount\"" ws ":" ws integer)?
opt-all           ::= (ws "," ws "\"all\"" ws ":" ws boolean)?
opt-enter         ::= (ws "," ws "\"enter\"" ws ":" ws boolean)?
opt-norm          ::= (ws "," ws "\"normalized\"" ws ":" ws boolean)?
opt-reason        ::= (ws "," ws "\"reason\"" ws ":" ws string)?
opt-summary       ::= (ws "," ws "\"summary\"" ws ":" ws string)?
opt-ann-args      ::= (ws "," ws ("\"shape\"" ws ":" ws ("\"box\"" | "\"circle\"" | "\"arrow\"") | "\"text\"" ws ":" ws string | "\"normalized\"" ws ":" ws boolean)){0,3}

string  ::= "\"" char* "\""
char    ::= [^"\\\x7F\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4})
integer ::= "-"? [0-9]+
number  ::= "-"? [0-9]+ ("." [0-9]+)?
boolean ::= "true" | "false"
ws      ::= [ \t]*
""".strip()


def should_use_grammar(model_id: str, configured: bool | None) -> bool:
    """Enable GBNF grammar automatically when explicitly requested or for models prone to op hallucination.

    Leaves Gemma 4 E4B + MTP unconstrained by default unless configured=True so MTP speculative
    draft acceptance stays at peak 700+ APM velocity, while hardening Qwen3-VL models automatically.
    """
    if configured is True:
        return True
    if configured is False:
        return False
    low = (model_id or "").lower()
    if "qwen3-vl" in low or "qwen3vl" in low:
        return True
    return False
