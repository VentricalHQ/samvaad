"""python -m voice_agent [--replay data/calls/<id>/record.json] [--speed 1.0]

Starts the operator console on http://localhost:<PORT>. Without --replay, "Start call" runs a
real CallSession whose audio comes from the operator's browser (AudioHub, /api/audio), so the
process needs no sound devices and can run in a container. Use --host 0.0.0.0 inside a pod.
"""
import argparse
import os

import uvicorn

from voice_agent.app.server import create_app
from voice_agent.config import Settings, load_settings
from voice_agent.events import EventBus


def build_app_settings(settings: Settings, call_options=None):
    """The Settings page's store (TECH-92): saved in Postgres when DATABASE_URL is set; the environment is the fallback; an option this server cannot run says why."""
    import time as _time  # noqa: PLC0415

    from voice_agent.app_settings import open_settings  # noqa: PLC0415
    from voice_agent.personas import list_personas  # noqa: PLC0415

    def env() -> dict:
        found = {}
        if os.environ.get("STT_SILENCE_MS"):
            found["stt_silence_ms"] = settings.stt_silence_ms
        if os.environ.get("WRITER_BACKEND"):
            found["writer"] = {"samvad": "likho", "sarvam": "sarvam"}.get(os.environ["WRITER_BACKEND"].strip().lower())
        return found

    seen: dict = {"at": 0.0, "up": False}

    def likho_up() -> bool:  # (the page polls: look at the local server at most every 10 s)
        if _time.monotonic() - seen["at"] > 10:
            from voice_agent.reply_writer.local_chat import available  # noqa: PLC0415

            seen.update(at=_time.monotonic(), up=bool(available()))
        return seen["up"]

    def availability() -> dict:
        from voice_agent.samvad_writer import writer_available  # noqa: PLC0415
        from voice_agent.train.shadow import load_chooser_for_call  # noqa: PLC0415

        likho = {} if likho_up() else {"likho": "the Likho server is not reachable from here"}
        if not writer_available(settings.data_dir):
            likho = {"likho": "the writer's data files (reply_writer/train.jsonl, curated.jsonl) are missing"}
        suno = {} if os.environ.get("SUNO_URL") else {"suno": "no Suno server is configured (SUNO_URL)"}
        led = {} if load_chooser_for_call(None) is not None else {"samvad_led": "no Chuno (reply chooser) model on this server"}
        return {"writer": likho, "likho_backup": {}, "listener": suno, "samvad_led": {True: led["samvad_led"]} if led else {}}

    app_settings = open_settings(env, availability, lambda: [p.id for p in list_personas()])
    if call_options is not None:  # GET /api/call/options: the defaults follow the Settings page
        def defaults() -> dict:
            saved = app_settings.saved()
            out = {"settings_source": {k: v["source"] for k, v in app_settings.values().items()}}
            if "stt_silence_ms" in saved:
                out["default_stt_silence_ms"] = saved["stt_silence_ms"]
            if "samvad_led" in saved:
                out["default_samvad_led"] = saved["samvad_led"]
            if "writer" in saved:
                out["default_samvad_writes"] = saved["writer"] != "off"
                out["default_writer_backend"] = "samvad" if saved["writer"] == "likho" else "sarvam"
            if "default_persona" in saved:
                out["default_persona"] = saved["default_persona"]
            if call_options.store is not None and ("default_persona" in saved or "default_script_family" in saved):
                try:
                    out["default_script"] = call_options.store.live(saved.get("default_persona", "pari"), saved.get("default_script_family"))["version"]
                except KeyError:
                    pass
            return out

        call_options.add(defaults)
    return app_settings


def build_bots(settings: Settings, script, app_settings):
    """The Bots tab (TECH-92): the personas as versioned records (seeded from content/personas/*.yaml). A call speaks with a bot's live version, else its yaml file."""
    from dataclasses import replace  # noqa: PLC0415

    from voice_agent.app.bots import create_router  # noqa: PLC0415
    from voice_agent.bots import open_bots  # noqa: PLC0415
    from voice_agent.personas import personas_dir, set_bot_source  # noqa: PLC0415

    store = getattr(script, "store", None)
    bots = open_bots(personas_dir(), audit=app_settings.record_event, scripts_of=(store.live_contents if store is not None else None))
    set_bot_source(bots)

    def synth(content: dict, text: str):
        from voice_agent.speech.tts import Tts  # noqa: PLC0415

        voice = content["voice"]
        s = replace(settings, tts_speaker=voice["tts_speaker"], voice_id=voice.get("voice_id") or None, tts_pace=float(voice.get("pace", 1.0)),
                    tts_pitch=float(voice.get("pitch", 0.0)), tts_temperature=voice.get("temperature"))
        return Tts(s).synth(text, "warm")

    def speakers() -> list[str]:  # the stock voices this server knows: the server's own, and every bot version's
        found = {settings.tts_speaker}
        for bot_id in bots.ids():
            found |= {r["content"]["voice"].get("tts_speaker") for r in bots.versions(bot_id)}
        return sorted(s for s in found if s)

    return create_router(bots, scripts_of_persona=(store.live_scripts if store is not None else None), synth=synth, audit=app_settings.record_event, speakers=speakers)


def real_session_factory(settings: Settings, bus: EventBus, store, hub, script=None):
    def factory(lead_name: str, mode: str, script_version: str | None = None, **chosen):  # (chosen: persona, model_version, ... passed on when build_session takes them)
        # Wiring of the real pipeline lives with CallSession (Track B); imported only when a call starts.
        import inspect  # noqa: PLC0415

        from voice_agent.session import build_session  # noqa: PLC0415

        kwargs = {"mic_factory": hub.mic_factory, "player": hub.player}
        if "mode" in inspect.signature(build_session).parameters:
            kwargs["mode"] = mode
        elif mode != settings.conversation_mode:
            # Never run a call in a different mode than the operator picked without saying so.
            raise RuntimeError(f"build_session cannot set the conversation mode per call yet (asked for {mode!r})")
        if script is not None and "script" in inspect.signature(build_session).parameters:
            kwargs["script"] = script
            if script_version:
                kwargs["script_version"] = script_version  # a chosen test version; None = the live one
        for key, value in chosen.items():  # other selectors (Track B's model_version): passed on when build_session takes them
            if key in inspect.signature(build_session).parameters:
                kwargs[key] = value
        return build_session(settings, bus, store, lead_name, **kwargs)

    return factory


def build_script(settings: Settings, live: bool):
    """(LiveScript, the /api/script router, CallOptions) for the script page and the call selectors: the versions are in Postgres when DATABASE_URL is set (seeded from the yaml
    on first start), otherwise the packaged yaml is served read-only. (None, None) if this build does not have it or it cannot start."""
    try:
        from voice_agent.app.script import create_router  # noqa: PLC0415
        from voice_agent.script_store import open_live_script  # noqa: PLC0415

        store, script = open_live_script(settings.agent_name)
        rewrite_chat = tts = None
        from voice_agent.nlu.interpreter import llm_enabled  # noqa: PLC0415

        if live and llm_enabled():  # (SARVAM_LLM=off: no Sarvam chat anywhere, so no rewrite of proposed answers; only Hindi is accepted)
            from voice_agent.nlu.interpreter import sarvam_chat  # noqa: PLC0415
            from voice_agent.speech.tts import Tts, default_cache_root  # noqa: PLC0415

            rewrite_chat = sarvam_chat(settings)
        if live:
            from voice_agent.speech.tts import Tts, default_cache_root  # noqa: PLC0415

            tts = Tts(settings, cache_root=default_cache_root())  # no request is made until a line is previewed
        from voice_agent.call_options import CallOptions  # noqa: PLC0415

        return script, create_router(store, rewrite_chat=rewrite_chat, data_dir=settings.data_dir, tts=tts), CallOptions(store)
    except Exception as exc:  # the call must still work from the packaged yaml
        print(f"script store unavailable ({exc}); calls use the packaged script and the Script page is off")
        return None, None, None


def build_recording(settings: Settings, script):
    """The /api/recording router (Track B): a stable script version gets its non-personalised lines recorded by the server, within RECORDING_CAP_INR.
    A thread looks for newly stable versions every minute. None when there is no script store or the build cannot start it."""
    if script is None:
        return None
    try:
        import threading  # noqa: PLC0415
        import time  # noqa: PLC0415

        from voice_agent.app.recording import RecordingQueue, create_router  # noqa: PLC0415
        from voice_agent.lines import LineLibrary, assets_dir  # noqa: PLC0415
        from voice_agent.speech.tts import Tts, default_cache_root  # noqa: PLC0415

        store = script.store
        from voice_agent.speech.tts import recording_voice  # noqa: PLC0415

        def tts_for(version):  # the voice of the persona the script is for, in the voice_key its calls will look for; never another persona's or the stock voice
            return Tts(recording_voice(settings, store.get(version)["content"]), cache_root=default_cache_root())

        def library_for(version):
            voice = recording_voice(settings, store.get(version)["content"])
            return LineLibrary.from_data(store.get(version)["content"], Tts(voice, cache_root=default_cache_root()).voice_key, assets_dir(), voice.agent_name)

        queue = RecordingQueue(settings.data_dir, store, library_for, tts_for, assets_dir(), cap_inr=settings.recording_cap_inr)

        def watch():
            while True:
                try:
                    queue.scan()
                except Exception as exc:  # the watcher must keep going
                    print(f"recording scan failed: {exc}")
                time.sleep(60)

        threading.Thread(target=watch, daemon=True).start()
        return create_router(queue)
    except Exception as exc:
        print(f"line recording unavailable ({exc})")
        return None


def build_leads(settings: Settings):
    """The /api/leads router (leads the bot made itself), or None if it cannot start."""
    try:
        from voice_agent.app.leads import create_router  # noqa: PLC0415
        from voice_agent.leads import open_leads  # noqa: PLC0415

        return create_router(open_leads(settings))
    except Exception as exc:
        print(f"leads unavailable ({exc}): the Referred leads list is off")
        return None


def build_scorecards(settings: Settings, store):
    """The human-likeness scorecard router (Track B), or None if it cannot start."""
    try:
        from voice_agent.app.scorecards import create_router  # noqa: PLC0415

        return create_router(store, settings.data_dir)
    except Exception as exc:
        print(f"scorecards unavailable ({exc})")
        return None


def build_corrections(settings: Settings, store):
    """The Samvaad corrections router (Track B), or None if it cannot start."""
    try:
        from voice_agent.app.corrections import create_router  # noqa: PLC0415
        from voice_agent.corrections import CorrectionStore  # noqa: PLC0415

        from voice_agent.train.percall import PerCallTrainer  # noqa: PLC0415

        trainer = PerCallTrainer(settings.data_dir, prod_batches=int(os.environ["PERCALL_PROD_BATCHES"]) if os.environ.get("PERCALL_PROD_BATCHES") else None) \
            if os.environ.get("PERCALL_TRAIN", "on").strip().lower() not in ("off", "0", "false", "no") else None  # (it needs the corpus database; without it a run fails with its reason)
        return create_router(CorrectionStore(settings.data_dir), store, settings.data_dir, trainer)
    except Exception as exc:
        print(f"Samvaad corrections unavailable ({exc})")
        return None


def build_objections_router(settings: Settings, live: bool, store=None, library=None):
    """The /api/objections router (Track A's library API), or None if this build doesn't have it.

    live=False (replay): no language model, so suggestions and call analysis are unavailable and a test run
    uses the parsers alone and costs nothing. live=True: suggestions, a full test run and the learning pass
    use the same Sarvam chat and Interpreter a call uses, plus the reviewer model. Building them makes no
    request; money is only spent when the operator confirms an action after seeing its estimate.
    `store` (the CallStore) lets the API show where a suggestion was said and re-run the learning pass.
    """
    try:
        from voice_agent.app.objections import create_router  # noqa: PLC0415
        from voice_agent.objections import open_library  # noqa: PLC0415
    except ImportError:
        print("objections API not available in this build: the Objections tab will show an error")
        return None
    chat = interpreter = review_chat = None
    from voice_agent.nlu.interpreter import llm_enabled  # noqa: PLC0415

    if live and llm_enabled():  # (SARVAM_LLM=off: suggestions, the review and a live test run need the chat API: off; the library itself still works)
        try:
            from voice_agent.lines import LineLibrary, assets_dir, content_path  # noqa: PLC0415
            from voice_agent.nlu.interpreter import Interpreter, sarvam_chat  # noqa: PLC0415
            from voice_agent.nlu.review import make_review_chat  # noqa: PLC0415
            from voice_agent.speech.tts import Tts  # noqa: PLC0415

            chat = sarvam_chat(settings)
            lines = LineLibrary.load(content_path(), Tts(settings).voice_key, assets_dir(), agent_name=settings.agent_name)
            interpreter = Interpreter(chat, lines.faq_index())
            review_chat = make_review_chat(settings)
        except Exception as exc:  # the library still works; only suggestions and a live test run are lost
            print(f"objections: language model unavailable ({exc}); suggestions are off and tests run on the parsers only")
            chat = interpreter = review_chat = None
    return create_router(library if library is not None else open_library(settings), chat=chat, interpret=interpreter, store=store, review_chat=review_chat)


def _no_stt_in_replay(_path):
    raise RuntimeError("Uploads need speech-to-text, which is off in replay mode")


def build_human_calls_router(settings: Settings, live: bool, library, bus: EventBus):
    """The /api/human-calls router (Track D), or None if this build does not have it.

    It must share `library` with the objections router: two copies would hold different data in memory and
    overwrite each other's file. live=False (replay): listing and cost estimates work, but an upload fails at once
    with a clear message instead of calling Sarvam."""
    try:
        from voice_agent.app.human_calls import create_router as create_human_calls_router  # noqa: PLC0415
        from voice_agent.human_calls import HumanCallStore  # noqa: PLC0415
    except ImportError:
        print("human-call upload not available in this build: the upload panel will show an error")
        return None
    store = HumanCallStore(settings.data_dir)
    if live:
        return create_human_calls_router(store, library, settings=settings, publish=bus.publish)
    return create_human_calls_router(store, library, transcribe=_no_stt_in_replay, publish=bus.publish)


def build_dataset_router(connect=None):
    """The read-only /api/dataset router over the corpus in Postgres, or None when there is no DATABASE_URL (the app then runs without it)."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        return None
    try:
        import psycopg  # noqa: PLC0415

        from voice_agent.app.dataset import create_router  # noqa: PLC0415
    except ImportError:
        return None
    return create_router(connect or (lambda: psycopg.connect(url, autocommit=True, connect_timeout=5, options="-c statement_timeout=20000")))


def main() -> None:
    ap = argparse.ArgumentParser(prog="voice_agent")
    ap.add_argument("--replay", help="path to a saved record.json to replay instead of calling")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"),
                    help="bind address; HOST env sets the default (0.0.0.0 in a container)")
    ap.add_argument("--speed", type=float, default=1.0, help="replay speed multiplier")
    args = ap.parse_args()

    if args.replay:
        os.environ.setdefault("SARVAM_API_KEY", "replay")  # replay needs no real key
    settings = load_settings()
    bus = EventBus()
    from voice_agent.store import CallStore  # noqa: PLC0415

    store = CallStore(settings.data_dir)
    hub = None
    script, script_router, call_options = build_script(settings, live=not args.replay)
    if call_options is not None:  # the model selector: GET /api/call/options also lists the intent models this machine has (Track B)
        from voice_agent.app.models import call_options_provider  # noqa: PLC0415

        call_options.add(*call_options_provider(settings.data_dir))
        from voice_agent.turn_taking import options_provider  # noqa: PLC0415

        call_options.add(*options_provider(settings))  # end-of-turn silence 500 vs 400 per call
        from voice_agent.call_options import samvad_led_options  # noqa: PLC0415
        from voice_agent.train.shadow import load_chooser_for_call  # noqa: PLC0415

        from voice_agent.call_options import samvad_writes_options  # noqa: PLC0415
        from voice_agent.samvad_writer import load_index, writer_available  # noqa: PLC0415

        import time as _time  # noqa: PLC0415

        from voice_agent.reply_writer.local_chat import available as samvad_server_up  # noqa: PLC0415

        _seen: dict = {"at": 0.0, "up": False}

        def _samvad_up() -> bool:  # (the console polls the options: look at the local server at most every 10 s)
            if _time.monotonic() - _seen["at"] > 10:
                _seen.update(at=_time.monotonic(), up=samvad_server_up())
            return _seen["up"]

        from voice_agent.reply_writer.local_chat import up_versions  # noqa: PLC0415

        _vseen: dict = {"at": 0.0, "v": []}

        def _versions() -> list[str]:  # (the adapter servers, looked at most every 10 s like the default one)
            if _time.monotonic() - _vseen["at"] > 10:
                _vseen.update(at=_time.monotonic(), v=up_versions())
            return _vseen["v"]

        call_options.add(*samvad_writes_options(lambda: writer_available(settings.data_dir), _samvad_up, lambda: (os.environ.get("WRITER_BACKEND") or "sarvam").strip().lower(), _versions))  # the per-call toggle "Samvaad writes replies": on by default when its data files are there

        from voice_agent.call_options import agent_options  # noqa: PLC0415
        from voice_agent.nlu.interpreter import llm_enabled as _llm_on  # noqa: PLC0415
        from voice_agent.speech import suno as _suno  # noqa: PLC0415

        _sunoseen: dict = {"at": 0.0, "up": False}

        def _suno_up() -> bool:  # (the console polls the options: look at the Suno server at most every 10 s)
            if _time.monotonic() - _sunoseen["at"] > 10:
                _sunoseen.update(at=_time.monotonic(), up=_suno.available())
            return _sunoseen["up"]

        call_options.add(agent_options(lambda: bool(_llm_on() and settings.sarvam_api_key), _suno_up))  # the instruction-led mode: its availability and default instruction
        if writer_available(settings.data_dir):
            import threading  # noqa: PLC0415

            threading.Thread(target=load_index, args=(settings.data_dir,), daemon=True).start()  # the examples index is built once, before the first call
        from voice_agent.call_options import listener_options  # noqa: PLC0415
        from voice_agent.speech import suno as _suno  # noqa: PLC0415

        _suno_seen: dict = {"at": -99.0, "up": False}

        def _suno_up() -> bool:  # (polled by the console: at most every 10 s)
            if _time.monotonic() - _suno_seen["at"] > 10:
                _suno_seen.update(at=_time.monotonic(), up=_suno.available())
            return _suno_seen["up"]

        from voice_agent.call_options import speed_options  # noqa: PLC0415

        call_options.add(*speed_options())  # "experimental speed" for Likho: per-call switches, all OFF by default
        call_options.add(*listener_options(_suno_up, lambda: (os.environ.get("LISTENER") or "sarvam").strip().lower()))  # the per-call listener: Sarvam (default) or Suno (Whisper on this Mac)
        call_options.add(*samvad_led_options(lambda: load_chooser_for_call(None) is not None, lambda: float(os.environ.get("SAMVAD_THRESHOLD", "0.7"))))
    if args.replay:
        from voice_agent.app.replay import ReplaySession  # noqa: PLC0415

        def factory(lead_name: str, mode: str, **_chosen):  # a replay shows the saved call's own mode
            return ReplaySession(bus, args.replay, speed=args.speed)
    else:
        from voice_agent.audio.hub import AudioHub  # noqa: PLC0415

        hub = AudioHub()
        factory = real_session_factory(settings, bus, store, hub, script=script)

    try:
        from voice_agent.objections import open_library  # noqa: PLC0415

        library = open_library(settings)  # ONE library, shared by the objections and human-call routers
    except ImportError:
        library = None
    objections = build_objections_router(settings, live=not args.replay, store=store, library=library)
    human_calls = build_human_calls_router(settings, live=not args.replay, library=library, bus=bus) if library is not None else None
    from voice_agent.app.gold import create_router as create_gold_router  # noqa: PLC0415
    from voice_agent.app.voice_test import create_router as create_voice_test_router  # noqa: PLC0415
    from voice_agent.app.prewarm import create_router as create_prewarm_router  # noqa: PLC0415
    from voice_agent.app.models import create_router as create_models_router  # noqa: PLC0415
    from voice_agent.app.labs import create_router as create_labs_router  # noqa: PLC0415

    recording = build_recording(settings, script) if not args.replay else None
    app_settings = build_app_settings(settings, call_options)
    from voice_agent.app.candidate_replies import create_router as create_candidates_router  # noqa: PLC0415
    from voice_agent.candidate_replies import open_candidates  # noqa: PLC0415

    candidate_store = open_candidates()  # the replies the writer spoke, for review (TECH-91)
    bots = build_bots(settings, script, app_settings)
    app = create_app(settings, bus, store, factory, replay=args.replay, hub=hub, objections=objections, human_calls=human_calls,
                     candidates=create_candidates_router(candidate_store, library), candidate_sink=candidate_store.add,
                     script=script_router, call_options=call_options, leads=build_leads(settings), models=create_models_router(settings.data_dir),
                     gold=create_gold_router(settings.data_dir), dataset=build_dataset_router(), labs=create_labs_router(settings),
                     voice_test=create_voice_test_router(settings.data_dir), recording=recording, corrections=build_corrections(settings, store), scorecards=build_scorecards(settings, store),
                     prewarm=create_prewarm_router(settings, script=script) if not args.replay else None, app_settings=app_settings, bots=bots)
    uvicorn.run(app, host=args.host, port=settings.port)


if __name__ == "__main__":
    main()
