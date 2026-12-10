"""Order 7 (optional): AgentCore Memory for lessons. DynamoDB's `lessons` (see state.py) stays the
source of truth that decide() and rejected_default() read from, because long-term memory records take
some time to appear after an event is written (section 8 of the deployment guide). This module is a
side channel: every call to State.add_lesson also writes the same line here, best effort, so the
service is actually used and demoable (`search_lessons`), without the agent's decisions depending on it.

One actor per trigger id, so `search_lessons(memory_id, trigger_id, ...)` only searches that trigger's
own history. Writes and searches are both no-ops (return None / []) when MS_MEMORY_ID is not set.

  .venv/bin/python src/memory_store.py --search T28 "festival points promotion"
"""
import os


def _manager():
    """May raise: a missing MS_MEMORY_ID returns None cleanly, but an import error (the SDK not bundled
    into a given Lambda's zip) or a bad region raises - callers must keep this inside their own try, not
    just the calls that follow it, or the write happens after the decision is already saved and the
    approver sees a 500 for something that was never meant to be load-bearing."""
    memory_id = os.environ.get("MS_MEMORY_ID")
    if not memory_id:
        return None
    from bedrock_agentcore.memory import MemorySessionManager
    return memory_id, MemorySessionManager(memory_id=memory_id, region_name=os.environ.get("AWS_REGION", "us-west-2"))


def write_lesson_event(trigger_id, action_id, outcome, text, at):
    """Best effort: a Memory outage - or the SDK simply not being bundled into this Lambda - must never
    block an approval. Returns True if the write went through."""
    try:
        m = _manager()
        if m is None:
            return False
        _, mgr = m
        from bedrock_agentcore.memory.constants import ConversationalMessage, MessageRole
        session = mgr.create_memory_session(actor_id=trigger_id, session_id=f"lessons-{trigger_id}")
        session.add_turns(messages=[ConversationalMessage(text=f"{action_id} {outcome}: {text}", role=MessageRole.ASSISTANT)],
                          event_timestamp=at)
        return True
    except Exception:
        return False


def search_lessons(trigger_id, query, top_k=3):
    """Semantic search over this trigger's past lessons. [] if Memory is off, not bundled, or not yet indexed."""
    try:
        m = _manager()
        if m is None:
            return []
        _, mgr = m
        session = mgr.create_memory_session(actor_id=trigger_id, session_id=f"lessons-{trigger_id}")
        records = session.search_long_term_memories(query=query, top_k=top_k)
        return [r.content if hasattr(r, "content") else str(r) for r in records]
    except Exception:
        return []


def main():
    import sys
    if "--search" in sys.argv:
        i = sys.argv.index("--search")
        trigger_id, query = sys.argv[i + 1], sys.argv[i + 2]
        for r in search_lessons(trigger_id, query):
            print(r)
        return
    print("MS_MEMORY_ID is", "set" if os.environ.get("MS_MEMORY_ID") else "not set")


if __name__ == "__main__":
    main()
