"""LiveKit desk assistant: a Simli talking avatar driven by Gemini Live, acting on the desk queue.

It reuses desk_voice's resolve -> read back -> confirm flow, so the voice path changes data exactly like the Speak button.
Run from backend/:  pip install -r agent-requirements.txt  then  python desk_agent.py dev
Needs LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET, GEMINI_API_KEY in .env; SIMLI_API_KEY + SIMLI_FACE_ID add the face.
"""
import asyncio
import json
import os

from app import config  # loads .env first, so the LiveKit and Anam plugins see their keys
from app.services import desk_voice
from app.services.desk import DeskError
from livekit import agents
from livekit.agents import Agent, AgentServer, AgentSession, RunContext, function_tool
from livekit.agents.llm import ToolError
from livekit.plugins import google, simli

INSTRUCTIONS = """You are Cheppu, the friendly assistant at a government office front desk. You help the desk staff member manage today's token queue.
Keep every reply to one or two short spoken sentences. Answer in the language the staff member uses (English, Telugu or Hindi).
For any queue request call desk_command with what they asked, in plain English (for example "call next", "A-7 served", "send A-7 to Tahsildar", "new token for Ramulu 9876543210").
When desk_command returns a read-back, say it as a question and wait. Call confirm_command only after they clearly say yes; if they say no, drop it.
When it asks which token, read the choices and pass the one they pick to confirm_command.
Never invent token numbers, names or results: only say what the tools return."""


class DeskAssistant(Agent):
    def __init__(self, by: str, room) -> None:
        super().__init__(instructions=INSTRUCTIONS)
        self.by, self.room, self.pending = by, room, None

    async def _tell_ui(self, msg: dict) -> None:
        await self.room.local_participant.publish_data(json.dumps(msg).encode(), reliable=True, topic="desk")

    @function_tool()
    async def desk_command(self, context: RunContext, command: str) -> str:
        """Understand a front desk request and prepare it. Nothing changes until confirm_command.

        Args:
            command: The staff member's request in plain English, e.g. "call next" or "A-7 served".
        """
        try:
            r = await asyncio.to_thread(desk_voice.resolve, command, self.by)
        except DeskError as e:
            raise ToolError(str(e)) from e
        act = r["nextAction"]
        if act == "navigate":
            await self._tell_ui({"type": "navigate", "target": r["target"]})
            return "Opened it on the screen."
        if act == "reject":
            return "Not understood. Suggest one of: " + "; ".join(r["suggestions"])
        self.pending = r["resolutionId"]
        if act == "disambiguate":
            return "Ask which one: " + ", ".join(c["label"] for c in r["candidates"])
        return f"Ask to confirm: {r['readBack']['summary']}?"

    @function_tool()
    async def confirm_command(self, context: RunContext, token: str | None = None) -> str:
        """Carry out the request prepared by desk_command, only after the staff member said yes.

        Args:
            token: The token they picked, e.g. "A-07", only when desk_command asked which one.
        """
        if not self.pending:
            raise ToolError("Nothing is waiting for confirmation; call desk_command first")
        try:
            out = await asyncio.to_thread(desk_voice.confirm, self.pending, self.by, token)
        except DeskError as e:
            raise ToolError(str(e)) from e
        self.pending = None
        await self._tell_ui({"type": "changed", "message": out["message"]})
        made = out["result"].get("token") if out["intent"] == "walk_in" else None
        return f"{out['message']} New token {made}." if made else out["message"]


server = AgentServer()


@server.rtc_session(agent_name=config.DESK_AGENT_NAME)
async def entry(ctx: agents.JobContext):
    by = (ctx.job.metadata or "").strip().lower()  # staff email, set by /api/desk/avatar/token
    if by not in config.ADMIN_EMAILS:
        return  # only tokens our backend minted for an admin carry a valid email
    session = AgentSession(llm=google.realtime.RealtimeModel(
        model=config.LIVE_MODEL, voice="Kore", api_key=config.GEMINI_API_KEY))
    if os.getenv("SIMLI_API_KEY") and os.getenv("SIMLI_FACE_ID"):  # no Simli keys: voice only, the page draws the SVG face
        avatar = simli.AvatarSession(simli_config=simli.SimliConfig(
            api_key=os.environ["SIMLI_API_KEY"], face_id=os.environ["SIMLI_FACE_ID"],
            max_session_length=1800, max_idle_time=300))  # match the 30 min join token; Simli bills only while joined
        await avatar.start(session, room=ctx.room)
        await avatar.wait_for_join(timeout=30)  # speech sent before the face joins is lost
    await session.start(room=ctx.room, agent=DeskAssistant(by, ctx.room))
    await session.generate_reply(instructions="Greet the staff member in one short sentence and ask what they need.")


if __name__ == "__main__":
    agents.cli.run_app(server)
