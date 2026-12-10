"""Long documents: cut-off or incomplete tool calls go back to the agent (never to a reviewer),
and client library documents are written in parts, then saved once. The LLM is scripted."""

from app.llm.router import Completion
from tests.conftest import call, make_agent, wait_for

TOOLS = ["find_client_docs", "draft_client_doc", "save_client_doc"]
SAVE = {"client": "Acme", "kind": "Positioning Report", "subject": "Singapore"}


def start(client, agent_id):
    r = client.post("/api/tasks", json={"title": "Positioning report: Acme, Singapore",
                                        "agent_id": agent_id, "description": "Fact pack..."})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def tool_results(seen):
    return [m for m in seen[-1]["messages"] if m["role"] == "tool"]


def test_a_cut_off_save_goes_back_to_the_agent_without_asking_anyone(client, script):
    turns, seen = script
    agent = make_agent(client, name="Strategist", tools=TOOLS)
    turns += [Completion("", 1, 16_000, 0, [call("save_client_doc", SAVE)], truncated=True),
              Completion("I'll write it in parts next time.", 1, 1, 0)]
    done = wait_for(client, start(client, agent["id"]), {"done", "failed", "needs_approval"})
    assert done["status"] == "done", done
    assert not client.get("/api/approvals").json()
    [result] = tool_results(seen)
    assert result["is_error"]
    assert "cut off at the output limit (16000 tokens)" in result["content"]
    assert "draft_client_doc" in result["content"]  # the agent has it, so it's suggested


def test_a_call_missing_required_arguments_is_not_sent_for_approval(client, script):
    turns, seen = script
    agent = make_agent(client, name="Strategist", tools=TOOLS)
    turns += [Completion("", 1, 1, 0, [call("save_client_doc", {"client": "Acme"})]),
              Completion("Fixed.", 1, 1, 0)]
    done = wait_for(client, start(client, agent["id"]), {"done", "failed", "needs_approval"})
    assert done["status"] == "done", done
    assert not client.get("/api/approvals").json()
    [result] = tool_results(seen)
    assert result["is_error"] and "Missing required argument(s): kind" in result["content"]


def test_a_document_is_drafted_in_parts_then_saved_once_with_approval(client, script):
    turns, seen = script
    agent = make_agent(client, name="Strategist", tools=TOOLS)
    part1 = "# Acme · Positioning Report · Singapore\n\n## 1. Executive synthesis\nOwn fintech."
    part2 = "## 2. The 6-layer map\n| Layer | Found |\n|---|---|\n| 1 | PDPA |"
    turns += [Completion("", 1, 1, 0, [call("draft_client_doc", {"content": part1}, "d1")]),
              Completion("", 1, 1, 0, [call("draft_client_doc", {"content": part2}, "d2")]),
              Completion("", 1, 1, 0, [call("save_client_doc", SAVE, "s1")]),
              Completion("Saved the report.", 1, 1, 0)]
    task_id = start(client, agent["id"])
    wait_for(client, task_id, {"needs_approval"})
    # the drafts ran without asking; only the save waits, showing the whole draft
    [approval] = client.get("/api/approvals").json()
    assert approval["action"] == "save_client_doc"
    [item] = approval["details"]["items"]
    assert item["name"] == "Acme · Positioning Report · Singapore"
    assert item["verb"] == "Save" and item["label"] == "Client library document"
    assert part1 in item["text"] and part2 in item["text"]
    assert item["text"].index("Executive synthesis") < item["text"].index("6-layer map")
    assert "in Marketo" not in approval["summary"]
    assert "Acme · Positioning Report · Singapore" in approval["summary"]
    drafted = [m for m in seen[-1]["messages"] if m["role"] == "tool"]
    assert all(not m["is_error"] for m in drafted) and "2. The 6-layer map" in drafted[-1][
        "content"]

    client.post(f"/api/approvals/{approval['id']}/decision", json={"approved": True})
    done = wait_for(client, task_id, {"done", "failed"})
    assert done["status"] == "done", done["result"]
    from app import client_library

    doc = client_library.client_docs("Acme")[0]
    assert doc.title == "Acme · Positioning Report · Singapore"
    assert doc.content == f"{part1}\n\n{part2}"
    # the draft is a file on the task, for people to read
    files = client.get(f"/api/tasks/{task_id}/attachments").json()
    assert any(f["filename"] == client_library.DRAFT_NAME for f in files)


def test_saving_needs_content_or_a_draft(db):
    import asyncio

    from app import client_library
    from app.agents.tools import save_client_doc

    assert save_client_doc.tool_call_schema.model_json_schema()["required"] == ["client", "kind"]
    out = asyncio.run(save_client_doc.coroutine(
        client="Acme", kind="Positioning Report", subject="SG", content="",
        runtime=type("R", (), {"state": {"task_id": None, "agent_id": "a"}})()))
    assert "Nothing to save" in out["error"]
    with __import__("pytest").raises(client_library.LibraryError, match="belong to a task"):
        client_library.add_to_draft(None, "text")
