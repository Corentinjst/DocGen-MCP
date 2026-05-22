{#- ─────────────────────────────────────────────────────────────
   Template Markdown — DocGen MCP (README Git)

   Variables attendues (cf. doc_template.html pour le détail) :
     - project, enabled_sections, source_tables, output_tables,
       transformations, dependencies, glossary, limitations
     - markdown_options : { toc, code_blocks_for_transformations, badges }

   Aucune valeur n'est inventée : toute donnée manquante est
   rendue avec la balise [À COMPLÉTER].
   ───────────────────────────────────────────────────────────── -#}
# {{ project.name | default("[À COMPLÉTER — nom du projet]") }}

_Documentation générée automatiquement par DocGen MCP
{%- if project.generated_at %} — {{ project.generated_at }}{% endif %}
{%- if project.type %} — type de projet : **{{ project.type }}**{% endif %}._

{% if markdown_options.toc %}
## Sommaire

{% if "description" in enabled_sections %}- [Description générale du projet](#description-générale-du-projet)
{% endif %}{% if "source_tables" in enabled_sections %}- [Tables sources](#tables-sources)
{% endif %}{% if "output_tables" in enabled_sections %}- [Tables créées / outputs](#tables-créées--outputs)
{% endif %}{% if "transformations" in enabled_sections %}- [Règles de gestion et transformations](#règles-de-gestion-et-transformations)
{% endif %}{% if "dependencies" in enabled_sections %}- [Dépendances entre fichiers](#dépendances-entre-fichiers)
{% endif %}{% if "glossary" in enabled_sections %}- [Glossaire métier](#glossaire-métier)
{% endif %}{% if "limitations" in enabled_sections %}- [Limitations et points d'attention](#limitations-et-points-dattention)
{% endif %}
{% endif %}
{# ── Description générale ── #}
{% if "description" in enabled_sections %}
## Description générale du projet

{% if project.description %}{{ project.description }}{% else %}_[À COMPLÉTER — description générale du projet]_{% endif %}
{% endif %}
{# ── Tables sources ── #}
{% if "source_tables" in enabled_sections %}
## Tables sources

{% if source_tables %}{% for table in source_tables %}
### {{ table.name | default("[À COMPLÉTER — nom de la table]") }}

**Rôle :** {% if table.role %}{{ table.role }}{% else %}_[À COMPLÉTER]_{% endif %}

{% if table.columns %}| Colonne | Type | Utilisée pour |
|---|---|---|
{% for col in table.columns %}| `{{ col.name }}` | {{ col.type | default("[À COMPLÉTER]") }} | {{ col.used_for | default("[À COMPLÉTER]") }} |
{% endfor %}
{% else %}_[À COMPLÉTER — colonnes utilisées dans cette table]_
{% endif %}
**Filtres appliqués :** {% if table.filters %}{% for f in table.filters %}`{{ f }}`{% if not loop.last %}, {% endif %}{% endfor %}{% else %}_aucun filtre détecté_{% endif %}

{% endfor %}{% else %}_[À COMPLÉTER — aucune table source détectée]_
{% endif %}
{% endif %}
{# ── Tables créées / outputs ── #}
{% if "output_tables" in enabled_sections %}
## Tables créées / outputs

{% if output_tables %}{% for table in output_tables %}
### {{ table.name | default("[À COMPLÉTER — nom de la table]") }}

{% if table.description %}{{ table.description }}{% else %}_[À COMPLÉTER — description de la table produite]_{% endif %}

{% if table.columns %}| Colonne | Type | Règle de calcul |
|---|---|---|
{% for col in table.columns %}| `{{ col.name }}` | {{ col.type | default("[À COMPLÉTER]") }} | {{ col.rule | default("[À COMPLÉTER]") }} |
{% endfor %}
{% else %}_[À COMPLÉTER — colonnes produites]_
{% endif %}
{% endfor %}{% else %}_[À COMPLÉTER — aucune table de sortie détectée]_
{% endif %}
{% endif %}
{# ── Règles de gestion et transformations ── #}
{% if "transformations" in enabled_sections %}
## Règles de gestion et transformations

{% if transformations %}{% for step in transformations %}
### {{ step.step_name | default("[À COMPLÉTER — nom de l'étape]") }}

{% if step.description %}{{ step.description }}{% else %}_[À COMPLÉTER — description en langage naturel]_{% endif %}

{% if step.pseudocode and markdown_options.code_blocks_for_transformations %}
```text
{{ step.pseudocode }}
```
{% endif %}
{% endfor %}{% else %}_[À COMPLÉTER — aucune transformation détectée]_
{% endif %}
{% endif %}
{# ── Dépendances entre fichiers ── #}
{% if "dependencies" in enabled_sections %}
## Dépendances entre fichiers

{% if dependencies %}{% for dep in dependencies %}
- **{{ dep.source_file }}**
{%- if dep.consumes %}
  - _Consomme :_ {{ dep.consumes | join(", ") }}
{%- endif %}
{%- if dep.produces %}
  - _Produit :_ {{ dep.produces | join(", ") }}
{%- endif %}
{% endfor %}{% else %}_[À COMPLÉTER — aucune dépendance détectée]_
{% endif %}
{% endif %}
{# ── Glossaire métier ── #}
{% if "glossary" in enabled_sections %}
## Glossaire métier

{% if glossary %}| Terme | Définition |
|---|---|
{% for entry in glossary %}| **{{ entry.term }}** | {{ entry.definition | default("[À COMPLÉTER]") }} |
{% endfor %}{% else %}_[À COMPLÉTER — aucun terme métier identifié]_
{% endif %}
{% endif %}
{# ── Limitations et points d'attention ── #}
{% if "limitations" in enabled_sections %}
## Limitations et points d'attention

{% if limitations %}{% for lim in limitations %}
> **{{ lim.area | default("[À COMPLÉTER]") }} :** {{ lim.note | default("[À COMPLÉTER]") }}
{% endfor %}{% else %}_Aucune limitation signalée par l'outil pour ce projet._
{% endif %}
{% endif %}
