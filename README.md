# DocGen MCP

MCP server that automatically generates technical documentation for data science and data analysis projects, from Python, SQL, and Jupyter code files.

> 💡 **What this tool does in one sentence**: you pass your code files (`.py`, `.sql`, `.ipynb`), it returns structured, readable documentation, ready to paste into SharePoint or a Git README.

---

## Features

- **Three supported file types**: Python scripts (`.py`), SQL queries (`.sql`, including dbt models with `ref()` / `source()`), Jupyter notebooks (`.ipynb`).
- **Two output formats**: HTML (clean style suitable for SharePoint) or Markdown (for a Git README).
- **Two output languages**: French (`fr`) or English (`en`). Documentation is fully translated (content written by the LLM **and** template titles/labels). French is the default language, overridable via `DEFAULT_LANGUAGE` or the `language` parameter of the tools.
- **LLM provider-agnostic**: thanks to [`litellm`](https://github.com/BerriAI/litellm), switch in a single line of configuration between Claude (Anthropic), GPT-4o (OpenAI), Ollama (local), Mistral, or any other OpenAI API-compatible provider.
- **Automatic project type inference**: ETL (presence of dbt `ref()`), notebook (majority of `.ipynb` files), or exploratory analysis (default case). The user can force the value if desired.
- **No content invention**: if information cannot be extracted from the code (e.g. the business role of a column), the documentation displays the `[TO BE COMPLETED]` tag to be filled in manually.
- **Three MCP tools exposed to OpenWebUI**: `generate_doc` (full generation), `preview_doc` (outline preview), `list_templates` (available sections).

---

## Prerequisites

- **Python 3.11** or newer.
- **`uv`** or **`pip`** to install dependencies.
- **An LLM API key** (Anthropic, OpenAI, etc.) **OR** a local Ollama server — your choice, see the [Switching LLM Provider](#switching-llm-provider) section.

### Environment variables

Configured via a `.env` file (see [.env.example](.env.example)).

| Variable | Required? | Default | Description |
|---|---|---|---|
| `LLM_MODEL` | Optional | `claude-sonnet-4-20250514` | Model identifier in litellm format (e.g. `gpt-4o`, `ollama/llama3`). |
| `LLM_API_KEY` | Provider-dependent | *(empty)* | API key for the provider. Leave empty for Ollama or an unauthenticated endpoint. |
| `LLM_BASE_URL` | Provider-dependent | *(empty)* | Base URL of the API. Required for Ollama and internal endpoints; optional for cloud providers. |
| `MAX_TOKENS` | Optional | `4096` | Maximum number of output tokens. |
| `OUTPUT_DIR` | Optional | `./output` | Directory where generated files are written. |
| `DEFAULT_FORMAT` | Optional | `markdown` | Default output format (`markdown` or `html`). |
| `DEFAULT_LANGUAGE` | Optional | `fr` | Default documentation language (`fr` or `en`), used when the `language` parameter is not provided at call time. |

---

## Installation

```bash
# Recommended: uv (faster)
uv pip install -e .

# Or with standard pip
pip install -e .

# Copy the configuration template and edit the values
cp .env.example .env
```

The `-e` option (editable mode) installs the project so that code changes take effect immediately, without reinstalling.

---

## Starting the MCP Server

Two equivalent ways:

```bash
# Via the script declared in pyproject.toml
docgen-mcp

# Or directly
python mcp_server.py
```

The server communicates over **stdio** (standard input/output), which is the mode used by OpenWebUI for MCP tools.

### Declaring in OpenWebUI

In the OpenWebUI administration interface, under the **MCP Tools** section (sometimes called **Tools** or **Function Calling**), add an entry pointing to the launch command above. OpenWebUI will start the server automatically on first use and communicate with it via stdio.

> **MCP** stands for *Model Context Protocol*: it is the standardised protocol that OpenWebUI uses to call external tools (such as DocGen MCP) from a conversation.

---

## Usage in OpenWebUI

Once the server is declared, three tools are available in the chat:

### `generate_doc` — full generation

Example user message:

> "Here is my `etl_sales.py` script [content pasted or file attached]. Generate the documentation in Markdown format."

The tool analyses the file, calls the LLM, and returns the rendered documentation (HTML or Markdown).

The optional `language` parameter allows choosing the language (`"fr"` or `"en"`):

> "Generate the documentation for this file in English, in HTML format." → `generate_doc(files=..., output_format="html", language="en")`

Without `language`, the value of `DEFAULT_LANGUAGE` (French by default) is used. The `language` parameter is also accepted by `preview_doc`.

### `list_templates` — available sections

> "What sections will be generated for an ETL project?"

The tool returns a Markdown listing, for each project type, the sections that will appear in the generated documentation (mandatory and optional), in order.

### `preview_doc` — outline preview

> "Give me the documentation outline for these files before generating it."

The tool returns only the outline (section headings + a one-sentence summary per section), without generating detailed content. Useful for validating the scope before a costly LLM call.

---

## Output Examples

### Markdown Excerpt

```markdown
# pipeline_sales

## General project description

ETL pipeline aggregating daily sales by customer.

## Source tables

### raw.sales

**Role:** Raw sales facts ingested from the CRM.

| Column | Type | Used for |
|---|---|---|
| `customer_id` | int | join with customers table |
| `amount` | numeric | revenue calculation |
| `order_date` | date | time filter |
```

### HTML Excerpt (simplified body)

```html
<h1>pipeline_sales</h1>
<h2>Source tables</h2>
<h3>raw.sales</h3>
<table>
  <tr><th>Column</th><th>Type</th><th>Used for</th></tr>
  <tr><td><code>customer_id</code></td><td>int</td><td>join with customers table</td></tr>
  <tr><td><code>amount</code></td><td>numeric</td><td>revenue calculation</td></tr>
  <tr><td><code>order_date</code></td><td>date</td><td>time filter</td></tr>
</table>
```

---

## Switching LLM Provider

All configuration goes through the `.env` file — no code changes are needed thanks to `litellm`.

| Provider | `LLM_MODEL` | `LLM_BASE_URL` | `LLM_API_KEY` |
|---|---|---|---|
| Claude (Anthropic) | `claude-sonnet-4-20250514` | *(empty)* | Anthropic API key |
| OpenAI | `gpt-4o` | *(empty)* | OpenAI API key |
| Ollama (local) | `ollama/llama3` | `http://localhost:11434` | *(empty)* |
| OpenWebUI internal | `claude-sonnet-4-20250514` | Internal URL (e.g. `https://openwebui.internal.company/api`) | Depending on internal configuration |

For the full list of compatible models and providers, see the [litellm documentation](https://docs.litellm.ai/docs/providers).

---

## Project Structure

```
docgen-mcp/
├── CLAUDE.md                  # Project specifications (architecture, conventions)
├── README.md                  # This file
├── pyproject.toml             # Dependencies and project configuration
├── config.py                  # Global configuration via pydantic-settings
│
├── mcp_server.py              # Entry point — fastmcp server (3 tools)
│
├── parsers/
│   ├── python_parser.py       # .py parsing via ast
│   ├── sql_parser.py          # .sql / dbt parsing via sqlglot
│   └── notebook_parser.py     # .ipynb parsing via nbformat
│
├── generators/
│   ├── prompt_builder.py      # LLM prompt construction (provider-agnostic)
│   └── doc_generator.py       # Orchestration: parsing → LLM → rendering
│
├── templates/
│   ├── doc_template.html      # Jinja2 HTML template — French (SharePoint)
│   ├── doc_template.md        # Markdown template — French (Git README)
│   ├── doc_template_en.html   # Jinja2 HTML template — English
│   ├── doc_template_en.md     # Markdown template — English
│   └── template_config.yaml   # Sections enabled per project type
│
└── tests/
    ├── samples/               # Example code files for tests
    ├── test_parsers.py        # Tests for the 3 parsers
    ├── test_generators.py     # Tests for the pipeline (mocked LLM)
    ├── test_mcp_server.py     # Tests for the 3 MCP tools
    └── test_language.py       # Tests for FR/EN language selection (mocked LLM)
```

Key files to consult:
- [config.py](config.py) — all configuration variables.
- [generators/doc_generator.py](generators/doc_generator.py) — complete pipeline.
- [generators/prompt_builder.py](generators/prompt_builder.py) — unique `litellm.completion()` call point.
- [templates/template_config.yaml](templates/template_config.yaml) — section list and their activation per project type (modifiable without touching Python code).

---

## Running Tests

```bash
pytest tests/ -v
```

Current coverage: **58 tests** across parsers (28), generators (13), MCP server (10), and language selection (7).

Tests use `unittest.mock.patch` on `litellm.completion`: **no real network calls are made**, and no API key is required to run them.

---

## Known Limitations

- Business information not present in the code (column role, variable meaning…) is marked `[TO BE COMPLETED]` in the generated documentation and must be filled in manually.
- Very long notebooks (more than 50 cells) may exceed the LLM context window; in that case, split the notebook or use a large-context model (Claude Sonnet, GPT-4o long-context).
- SQL parsing assumes broadly standard syntax (compatible with `sqlglot`); certain proprietary dialects or very specific syntaxes may only be partially supported — uninterpreted areas surface in the *Limitations and points of attention* section of the generated documentation.
