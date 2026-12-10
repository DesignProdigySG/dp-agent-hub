"""Positioning reports: the two presets, the library kind and the Word download."""

import asyncio
import io

import pytest
from docx import Document
from sqlmodel import select

TEAM = ("terrain_researcher", "positioning_strategist")

REPORT = """# Acme · Positioning Report · Singapore
_Prepared 1 Dec 2026. Confidence: **medium**._

## 1. Executive synthesis
Own the **mid-market fintech** niche. See [MAS TRM](https://www.mas.gov.sg/trm).

## 2. The 6-layer map
| Layer | What we found | Constraint or fertility | Key sources |
|---|---|---|---|
| 1 Bedrock | PDPA and MAS TRM | Constraint | [PDPC](https://www.pdpc.gov.sg) |
| 4 Soils | Manual reconciliation \\| spreadsheets | Fertile | Job posts |

## 6. The play
1. Lead with niche differentiation
2. Partner with the core-banking incumbents
   - co-sell through their marketplace
- Proof: *two* local case studies
- Use `extra_snippets` for G2

> Low confidence on SOM.

```
TAM 4,200 -> SAM 900 -> SOM 60
```
"""


@pytest.mark.parametrize("preset", TEAM)
def test_the_positioning_presets_install_with_the_playbook(client, preset):
    from app import presets
    from app.agents import registry
    from app.agents.tools import HUB_TOOLS
    from app.db import KnowledgeDoc, session

    assert asyncio.run(presets.install(preset)) == (preset, "created")
    agent = registry.get(preset)
    assert set(agent.tools) <= {t.name for t in HUB_TOOLS}
    with session() as s:
        titles = {d.title for d in s.exec(select(KnowledgeDoc)).all()
                  if d.id in agent.knowledge_ids}
    assert titles == {"Adaptive Market Terrain Playbook"}
    assert "Adaptive Market Terrain Playbook" in agent.instructions
    if preset == "terrain_researcher":
        assert "save_client_doc" not in agent.tools and "hand_off" in agent.tools
        assert "Positioning Strategist" in agent.instructions  # its hand-off target, by name
        assert "Country:" in agent.templates[0]["description"]
    else:
        assert agent.model_tier == "strong" and "save_client_doc" in agent.tools
        assert '"Positioning Report"' in agent.instructions
    assert asyncio.run(presets.install(preset))[1] == "unchanged"


def test_the_team_shares_one_copy_of_the_playbook(client):
    from app import presets
    from app.db import KnowledgeDoc, session

    for p in TEAM:
        asyncio.run(presets.install(p))
    with session() as s:
        titles = [d.title for d in s.exec(select(KnowledgeDoc)).all()]
    assert titles.count("Adaptive Market Terrain Playbook") == 1


def test_the_researcher_can_hand_off_to_the_strategist_by_name(client):
    from app import handoff, presets

    for p in TEAM:
        asyncio.run(presets.install(p))
    task = handoff.create(from_task_id=None, from_agent_id="terrain_researcher",
                          to="Positioning Strategist", title="Positioning report: Acme, SG",
                          brief="# Fact pack · Acme · Singapore")
    assert task.agent_id == "positioning_strategist"


def test_positioning_reports_are_saved_by_country(db):
    from app import client_library

    out = asyncio.run(client_library.save("Acme", "positioning report", "Singapore", REPORT))
    assert out["saved"] == "Acme · Positioning Report · Singapore"
    found = asyncio.run(client_library.find("acme"))
    assert any("Positioning Report" in d["title"] for d in found["documents"])


def test_markdown_becomes_a_word_document():
    from app.docx_export import filename, to_docx

    doc = Document(io.BytesIO(to_docx(REPORT, "Acme · Positioning Report · Singapore")))
    paras = [(p.style.name, p.text) for p in doc.paragraphs if p.text.strip()]
    assert paras[0] == ("Title", "Acme · Positioning Report · Singapore")
    assert ("Heading 1", "1. Executive synthesis") in paras
    assert ("List Number", "Lead with niche differentiation") in paras
    assert ("List Bullet 2", "co-sell through their marketplace") in paras
    assert ("List Bullet", "Proof: two local case studies") in paras
    synthesis = next(p for p in doc.paragraphs if p.text.startswith("Own the"))
    assert [r.text for r in synthesis.runs if r.bold] == ["mid-market fintech"]
    assert "MAS TRM" in synthesis._p.xml and "w:hyperlink" in synthesis._p.xml
    assert any("TAM 4,200" in t for _, t in paras)
    table = doc.tables[0]
    assert [c.text for c in table.rows[0].cells] == ["Layer", "What we found",
                                                     "Constraint or fertility", "Key sources"]
    assert len(table.rows) == 3
    assert table.rows[2].cells[1].text == "Manual reconciliation | spreadsheets"
    assert doc.core_properties.title == "Acme · Positioning Report · Singapore"
    assert filename("Acme · Positioning Report · Singapore") == \
        "Acme - Positioning Report - Singapore.docx"
    assert "/" not in filename("../../etc/passwd") and filename("") == "document.docx"


def test_a_library_document_downloads_as_word(client):
    doc = client.post("/api/knowledge", json={
        "title": "Acme · Positioning Report · Singapore", "content": REPORT}).json()
    r = client.get(f"/api/knowledge/{doc['id']}/docx")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml")
    assert 'filename="Acme - Positioning Report - Singapore.docx"' in \
        r.headers["content-disposition"]
    assert Document(io.BytesIO(r.content)).tables
    assert client.get("/api/knowledge/nope/docx").status_code == 404
