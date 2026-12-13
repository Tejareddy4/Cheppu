"""LiveKit audio worker for the existing citizen application conversation.

The browser keeps the established serialized form/RAG API path. Tools use targeted
RPC, so a second implementation cannot bypass its verification and confirmation UI.
Run: python voice_agent.py start
"""
import asyncio
import json
import uuid
from typing import Literal

from app import config
from app.services.voice_instructions import voice_instructions
from google.genai import types
from livekit import agents, rtc
from livekit.agents import Agent, AgentServer, AgentSession, RunContext, function_tool, room_io
from livekit.agents.llm import ToolError
from livekit.plugins import google

SAY = "Speak exactly this text in its original language, without additions or tool calls: "


class CitizenVoice(Agent):
    def __init__(self, room, identity: str, lang: str):
        prompt, _ = voice_instructions(lang)
        super().__init__(instructions=prompt)
        self.room, self.identity = room, identity
        self.paused = False

    async def request(self, name: str, args: dict) -> dict:
        if self.paused:
            return {"say": ""}
        request_id = uuid.uuid4().hex
        try:
            result = await self.room.local_participant.perform_rpc(
                destination_identity=self.identity, method="cheppu.tool",
                payload=json.dumps({"id": request_id, "name": name, "args": args}), response_timeout=30)
            return json.loads(result)
        except asyncio.CancelledError:
            # Cancel pending UI callbacks when a spoken interruption cancels a tool.
            await self.room.local_participant.publish_data(
                json.dumps({"action": "cancel", "id": request_id}).encode(), reliable=True, topic="cheppu.voice",
                destination_identities=[self.identity])
            raise
        except Exception as exc:
            raise ToolError("The application could not finish that request. Ask the user to try again.") from exc

    @function_tool()
    async def cheppu_turn(self, context: RunContext, utterance: str,
                          age_band: Literal["young", "adult", "senior"] = "adult") -> dict:
        """Process exactly one citizen utterance through the existing application flow."""
        return await self.request("cheppu_turn", {"utterance": utterance, "age_band": age_band})

    @function_tool()
    async def cheppu_ask(self, context: RunContext, question: str) -> dict:
        """Answer a citizen's question using the application's official-document retrieval."""
        return await self.request("cheppu_ask", {"question": question})


server = AgentServer(num_idle_processes=1, port=8081, drain_timeout=30)


@server.rtc_session(agent_name=config.LIVEKIT_VOICE_AGENT)
async def entry(ctx: agents.JobContext):
    metadata = json.loads(ctx.job.metadata or "{}")
    identity, lang = metadata.get("identity", ""), metadata.get("lang", "")
    if not identity.startswith("citizen-") or lang not in ("te-IN", "hi-IN", "ta-IN", "kn-IN", "ml-IN", "en-IN"):
        return
    await ctx.connect(auto_subscribe=agents.AutoSubscribe.AUDIO_ONLY)
    await ctx.wait_for_participant(identity=identity)
    agent = CitizenVoice(ctx.room, identity, lang)
    _, hint = voice_instructions(lang)
    session = AgentSession(llm=google.realtime.RealtimeModel(
        model=config.LIVE_MODEL, voice=config.GEMINI_VOICE, api_key=config.GEMINI_API_KEY,
        input_audio_transcription=types.AudioTranscriptionConfig(language_codes=hint),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                silence_duration_ms=config.LIVEKIT_VOICE_SILENCE_MS,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW),
            activity_handling=types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS)),
        turn_detection="realtime_llm")

    @ctx.room.local_participant.register_rpc_method("cheppu.control")
    async def control(data: rtc.RpcInvocationData) -> str:
        if data.caller_identity != identity:
            raise rtc.RpcError(1500, "Not authorized")
        command = json.loads(data.payload)
        action = command.get("action")
        if action in ("pause", "hold"):
            agent.paused = True
            session.input.set_audio_enabled(False)
            session.clear_user_turn()
            if action == "pause":
                await session.interrupt(force=True)
        elif action == "resume":
            session.clear_user_turn()
            agent.paused = False
            session.input.set_audio_enabled(True)
        elif action == "interrupt":
            await session.interrupt(force=True)
        elif action == "say":
            text = str(command.get("text", ""))[:12000]
            if text:
                session.generate_reply(instructions=SAY + text)
        else:
            raise rtc.RpcError(1500, "Unknown voice command")
        return "ok"

    await session.start(agent=agent, room=ctx.room, record=False,
                        room_options=room_io.RoomOptions(participant_identity=identity, text_input=False,
                                                         text_output=False, close_on_disconnect=True))
    # Set only after the model and command handler are ready; the client waits before greeting.
    await ctx.room.local_participant.set_attributes({"cheppu.voice": "ready"})
    # Bound a forgotten browser session independently of the token's join expiry.
    async def limit_session():
        await asyncio.sleep(1800)
        await session.aclose()
        ctx.shutdown(reason="voice session time limit")
    lifetime = asyncio.create_task(limit_session())
    async def cleanup():
        lifetime.cancel()
        await session.aclose()
    ctx.add_shutdown_callback(cleanup)


if __name__ == "__main__":
    agents.cli.run_app(server)
