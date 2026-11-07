"""
PLaMo 3 Translate on llama-server (`--jinja`) through Client.plamo3translate().
The translation options are chat-template variables, not prompt text, so they
travel in extra_body.chat_template_kwargs. Client's history alternates source and
translation, which is exactly the model's translation-history format, so each
paragraph is translated with the earlier pairs as context.

Model card (options, prompt format, GGUF downloads):
https://huggingface.co/pfnet/plamo-3-translate-0.8b
"""

from llm7shi import Client
from llm7shi.utils import parse_model_args

args = parse_model_args(__doc__, default_model="llama.cpp:plamo-3-translate")

paragraphs = [
    "プロジェクトの管理画面を開きます。",
    "進行中のタスクがすべて表示されます。",
    "オーナーでフィルタリングすることもできます。",
]

client = Client.plamo3translate(
    "en",
    model=args.model,
    source_lang="ja",
    context="プロジェクト管理ツールのヘルプページです。",
    show_params=False,
)

for i, paragraph in enumerate(paragraphs):
    if i == len(paragraphs) - 1:
        # glossary applies to the current paragraph only, so it is set per call
        client.extra_body["chat_template_kwargs"]["glossary"] = [
            {"source": "オーナー", "target": "assignee"},
        ]
    print(f"> {paragraph}")
    client(paragraph)
    print()

print("--- English to polite Japanese (separate client, no history) ---")
ja = Client.plamo3translate("ja", model=args.model, form="polite", show_params=False)
ja("This system is convenient.")
print()
