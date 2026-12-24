"""CLI parser and JSON result printer."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from engine.commands import (
    run_assemble,
    run_assemble_direction_inputs,
    run_behavior_add,
    run_behavior_due,
    run_behavior_list,
    run_behavior_settle,
    run_compartment_touch,
    run_freeze,
    run_import,
    run_init,
    run_new_save,
    run_params_checksum,
    run_params_facts,
    run_params_precheck,
    run_params_prolong,
    run_params_record,
    run_params_stimulus,
    run_params_willingness,
    run_perturb_add,
    run_perturb_apply,
    run_perturb_dismiss,
    run_perturb_list,
    run_day_refresh,
    run_replan,
    run_roll,
    run_seed_screen,
    run_seed_select,
    run_segment_close,
    run_segment_open,
    run_segment_beats,
    run_segment_script,
    run_segment_set_direction,
    run_status,
    run_timeline_resume,
    run_timeline_status,
    run_timeline_stop,
    run_verify,
)
from engine.cabin import (
    run_cabin_acquire,
    run_cabin_force_open,
    run_cabin_lock_status,
    run_cabin_release,
    run_dialogue_list,
    run_dialogue_record,
)
from engine.cast import run_cast_draw
from engine.commands import run_clothing_register_weather, run_clothing_show
from engine.passby import run_passby_roll
from engine.abc import load_insiders, load_table, next_rung, proven_classes
from engine import config as config_mod
from engine.errors import EngineError
from engine.precheck import STANDALONE_KINDS, run_check
from engine.refusal import run_refusal_list, run_refusal_log
from engine.store import append_audit
from engine.templates import run_template


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise EngineError("usage", message)


def build_parser():
    parser = _Parser(prog="engine.py", description="Simulation engine CLI")
    sub = parser.add_subparsers(dest="command")

    p_init = sub.add_parser("init", help="create empty data layout")
    p_init.add_argument("datadir")

    p_new = sub.add_parser(
        "new-save",
        help="create a Day-1 dataset from character base archives",
    )
    p_new.add_argument("datadir")
    p_new.add_argument("srcdir")

    p_import = sub.add_parser("import", help="copy operator files into the layout")
    p_import.add_argument("datadir")
    p_import.add_argument("srcdir")
    p_import.add_argument("mapping")

    p_seg = sub.add_parser("segment", help="open or close a segment")
    seg_sub = p_seg.add_subparsers(dest="segment_cmd")
    p_open = seg_sub.add_parser("open", help="open a new segment")
    p_open.add_argument("datadir")
    p_open.add_argument("segment")
    p_close = seg_sub.add_parser("close", help="close the open segment")
    p_close.add_argument("datadir")
    p_close.add_argument("closing")
    p_close.add_argument("--advance", action="store_true")
    p_setdir = seg_sub.add_parser(
        "set-direction", help="set direction and grains after seed screening"
    )
    p_setdir.add_argument("datadir")
    p_setdir.add_argument("direction")
    p_beats = seg_sub.add_parser(
        "beats",
        help="certify the derivation layer and store Q34 beat records",
    )
    p_beats.add_argument("datadir")
    p_beats.add_argument("beats", nargs="?", default=None)
    p_script = seg_sub.add_parser(
        "script", help="install the segment's steps from the frozen beats"
    )
    p_script.add_argument("datadir")
    p_script.add_argument("steps")

    p_seed = sub.add_parser("seed", help="screen or select seed pools")
    seed_sub = p_seed.add_subparsers(dest="seed_cmd")
    p_screen = seed_sub.add_parser(
        "screen",
        help="ignition judgment for the open segment's seed pools "
        "(p = 0.2 + 0.3 * libido/100; dices entry and actor)",
    )
    p_screen.add_argument("datadir")
    p_select = seed_sub.add_parser("select", help="select fired seed pool entries")
    p_select.add_argument("datadir")
    p_select.add_argument(
        "--selected",
        action="append",
        default=[],
        metavar="POOL=ENTRY",
        help="pool_id=entry_id (repeatable)",
    )
    p_select.add_argument(
        "--executors",
        action="append",
        default=[],
        metavar="POOL=ID,ID",
        help="pool_id=char_id[,char_id...] for a pool selected in this call",
    )

    p_asm = sub.add_parser("assemble", help="build a derivation package")
    p_asm.add_argument("datadir")
    p_asm.add_argument("character_id")
    p_asm.add_argument("grain_no")
    p_asm.add_argument("--supersede", action="store_true")

    p_adi = sub.add_parser(
        "assemble-direction-inputs",
        help="assemble the direction-judgment input pack for the open segment",
    )
    p_adi.add_argument("datadir")

    p_fr = sub.add_parser("freeze", help="append a frozen beat and grow other ledgers")
    p_fr.add_argument("datadir")
    p_fr.add_argument("character_id")
    p_fr.add_argument("grain_no")
    p_fr.add_argument("intent")

    p_roll = sub.add_parser("roll", help="weighted dice roll")
    p_roll.add_argument("datadir")
    p_roll.add_argument("character_id")
    p_roll.add_argument("odds")

    p_st = sub.add_parser("status", help="print world and segment status")
    p_st.add_argument("datadir")

    p_v = sub.add_parser("verify", help="integrity scan")
    p_v.add_argument("datadir")
    p_v.add_argument(
        "--mode", choices=("full", "incremental"), default="full"
    )
    p_v.add_argument(
        "--write-baseline",
        action="store_true",
        help="record this full verify's findings as the known-stock "
        "baseline (verify_baseline.json); later full verifies report "
        "them under baseline_findings instead of blocking on them",
    )

    p_replan = sub.add_parser(
        "replan",
        help="protagonist adjusts the remaining day axis after a close",
    )
    p_replan.add_argument("datadir")
    p_replan.add_argument("record")

    p_refresh = sub.add_parser(
        "day-refresh",
        help="apply one character's day-change refresh at the seam",
    )
    p_refresh.add_argument("datadir")
    p_refresh.add_argument("record")

    p_tpl = sub.add_parser(
        "template",
        help="print the engine skeleton, vocabularies and notes for one input kind",
    )
    p_tpl.add_argument("kind")
    p_tpl.add_argument("--datadir", default=None,
                       help="content pack directory for vocabularies/notes")

    p_chk = sub.add_parser(
        "check",
        help="validate one input file with the submission validators, writing nothing",
    )
    p_chk.add_argument("kind")
    p_chk.add_argument("first")
    p_chk.add_argument("second", nargs="?")

    p_comp = sub.add_parser("compartment", help="persistent protagonist cockpit")
    comp_sub = p_comp.add_subparsers(dest="compartment_cmd")
    p_touch = comp_sub.add_parser(
        "touch",
        help="write back one protagonist cockpit",
    )
    p_touch.add_argument("datadir")
    p_touch.add_argument("payload")

    p_pert = sub.add_parser("perturb", help="perturbation queue")
    pert_sub = p_pert.add_subparsers(dest="perturb_cmd")
    p_add = pert_sub.add_parser("add", help="enqueue a pending perturbation")
    p_add.add_argument("datadir")
    p_add.add_argument("perturbation")
    p_list = pert_sub.add_parser("list", help="print the perturbation queue")
    p_list.add_argument("datadir")
    p_dismiss = pert_sub.add_parser("dismiss", help="dismiss a pending perturbation")
    p_dismiss.add_argument("datadir")
    p_dismiss.add_argument("id")
    p_dismiss.add_argument("--reason", required=True)
    p_apply = pert_sub.add_parser(
        "apply",
        help="apply a rescript, optionally with a revised day and appointments file",
    )
    p_apply.add_argument("datadir")
    p_apply.add_argument("id")
    p_apply.add_argument("--rescript", required=True)
    p_apply.add_argument("--day", default=None)
    p_apply.add_argument("--appointments", default=None)

    p_params = sub.add_parser("params", help="engine-owned parameter state")
    params_sub = p_params.add_subparsers(dest="params_cmd")
    p_record = params_sub.add_parser(
        "record", help="append one ledger row and update current values"
    )
    p_record.add_argument("datadir")
    p_record.add_argument("record")
    p_facts = params_sub.add_parser(
        "facts",
        help="record structured facts for the open segment",
    )
    p_facts.add_argument("datadir")
    p_facts.add_argument("facts")
    p_stim = params_sub.add_parser(
        "stimulus",
        help="file stimulus facts and claims for the open segment",
    )
    p_stim.add_argument("datadir")
    p_stim.add_argument("stimulus")
    p_pre = params_sub.add_parser(
        "precheck",
        help="run pleasure/sleep crossing and check script claims",
    )
    p_pre.add_argument("datadir")
    p_will = params_sub.add_parser(
        "willingness",
        help="compute a willingness ledger from current parameter state",
    )
    p_will.add_argument("datadir")
    p_will.add_argument("request")
    p_cksum = params_sub.add_parser(
        "checksum",
        help="print the params checksum a replan state_ref must carry",
    )
    p_cksum.add_argument("datadir")
    p_cksum.add_argument("character_id")
    p_prolong = params_sub.add_parser(
        "prolong",
        help="judge a segment prolongation from the main actor's willingness",
    )
    p_prolong.add_argument("datadir")
    p_prolong.add_argument("--segment-id", required=True)
    p_prolong.add_argument("--actor")
    p_prolong.add_argument("--base", type=int)
    p_prolong.add_argument(
        "--actors",
        help="multi-actor declarations ACTOR:BASE,ACTOR:BASE; "
        "the highest total decides the prolongation",
    )

    p_cast = sub.add_parser("cast", help="program-drawn cast presence")
    cast_sub = p_cast.add_subparsers(dest="cast_cmd")
    p_cast_draw = cast_sub.add_parser(
        "draw", help="draw one scene's cast for one segment (deterministic)"
    )
    p_cast_draw.add_argument("datadir")
    p_cast_draw.add_argument("--segment-id", required=True)
    p_cast_draw.add_argument("--scene", required=True)
    p_cast_draw.add_argument(
        "--force",
        action="append",
        default=[],
        metavar="ID",
        help="character id required present by a hard input (repeatable)",
    )

    p_passby = sub.add_parser("passby", help="program-drawn Passby pass-by roll")
    passby_sub = p_passby.add_subparsers(dest="passby_cmd")
    p_passby_roll = passby_sub.add_parser(
        "roll", help="judge one pass-by boundary (deterministic)"
    )
    p_passby_roll.add_argument("datadir")
    p_passby_roll.add_argument("--after-segment", required=True)
    p_passby_roll.add_argument(
        "--boundary", required=True, choices=["depart", "arrive"]
    )

    p_abc = sub.add_parser("abc", help="ABC grading table")
    abc_sub = p_abc.add_subparsers(dest="abc_cmd")
    p_abc_show = abc_sub.add_parser(
        "show", help="table hash, insiders, achieved coordinates"
    )
    p_abc_show.add_argument("datadir")

    p_beh = sub.add_parser("behavior", help="behavior ledger")
    beh_sub = p_beh.add_subparsers(dest="behavior_cmd")
    p_badd = beh_sub.add_parser("add", help="record one determined behavior")
    p_badd.add_argument("datadir")
    p_badd.add_argument("behavior")
    p_blist = beh_sub.add_parser("list", help="print the behavior ledger")
    p_blist.add_argument("datadir")
    p_bsettle = beh_sub.add_parser("settle", help="settle one behavior by a structured event")
    p_bsettle.add_argument("datadir")
    p_bsettle.add_argument("settlement")
    p_bdue = beh_sub.add_parser("due", help="list due behaviors that are not yet settled")
    p_bdue.add_argument("datadir")

    p_cloth = sub.add_parser(
        "clothing", help="daily weather registration and outfit state"
    )
    cloth_sub = p_cloth.add_subparsers(dest="clothing_cmd")
    p_weather = cloth_sub.add_parser(
        "register-weather",
        help="register the day weather and program-select outfits",
    )
    p_weather.add_argument("datadir")
    p_weather.add_argument(
        "--file", required=True,
        help="weather payload JSON {date,high,low,precip_prob,code,source,overrides?}",
    )
    p_cshow = cloth_sub.add_parser("show", help="show registered weather and outfits")
    p_cshow.add_argument("datadir")
    p_cshow.add_argument("--person", default=None)
    p_cabin = sub.add_parser(
        "cabin", help="protagonist cabin encapsulation lock")
    cabin_sub = p_cabin.add_subparsers(dest="cabin_cmd")
    p_lock_status = cabin_sub.add_parser(
        "lock-status", help="print the cabin encapsulation lock state")
    p_lock_status.add_argument("datadir")
    p_acquire = cabin_sub.add_parser(
        "acquire", help="acquire the cabin lock for one task")
    p_acquire.add_argument("datadir")
    p_acquire.add_argument(
        "--purpose", required=True,
        choices=["intent", "writeback", "dialogue"])
    p_acquire.add_argument("--segment", default=None)
    p_acquire.add_argument("--grain", type=int, default=None)
    p_acquire.add_argument("--ttl-minutes", type=int, default=10)
    p_acquire.add_argument("--holder", default=None)
    p_release = cabin_sub.add_parser(
        "release", help="release the cabin lock by task marker")
    p_release.add_argument("datadir")
    p_release.add_argument("--task-id", required=True)
    p_force = cabin_sub.add_parser(
        "force-open", help="force-open the cabin lock with a trace")
    p_force.add_argument("datadir")
    p_force.add_argument("--reason", required=True)

    p_dlg = sub.add_parser(
        "dialogue", help="protagonist dialogue memory channel")
    dlg_sub = p_dlg.add_subparsers(dest="dialogue_cmd")
    p_dlg_record = dlg_sub.add_parser(
        "record", help="record one dialogue round into protagonist memory")
    p_dlg_record.add_argument("datadir")
    p_dlg_record.add_argument("--file", required=True)
    p_dlg_list = dlg_sub.add_parser(
        "list", help="list recent dialogue memory entries")
    p_dlg_list.add_argument("datadir")
    p_dlg_list.add_argument("--limit", type=int, default=20)

    p_skel = sub.add_parser(
        "skeleton", help="perceived skeleton prose memory")
    skel_sub = p_skel.add_subparsers(dest="skeleton_cmd")
    p_skel_recent = skel_sub.add_parser(
        "recent", help="recent settled segments' rendered perceived prose")
    p_skel_recent.add_argument("datadir")
    p_skel_recent.add_argument("--limit", type=int, default=3)
    p_skel_render = skel_sub.add_parser(
        "render", help="render a skeleton JSON file to prose")
    p_skel_render.add_argument("file")

    p_selfk = sub.add_parser(
        "self-knowledge",
        help="cabin self-knowledge section")
    selfk_sub = p_selfk.add_subparsers(dest="self_knowledge_cmd")
    p_selfk_show = selfk_sub.add_parser(
        "show", help="extract self_knowledge from protagonist archive")
    p_selfk_show.add_argument("datadir")

    p_ref = sub.add_parser(
        "refusal", help="executor refusal/timeout/pass log")
    ref_sub = p_ref.add_subparsers(dest="refusal_cmd")
    p_ref_log = ref_sub.add_parser(
        "log", help="append one refusal-log entry")
    p_ref_log.add_argument("datadir")
    p_ref_log.add_argument("--segment", required=True)
    p_ref_log.add_argument("--step", required=True)
    p_ref_log.add_argument("--channel", required=True)
    p_ref_log.add_argument("--attempt", required=True, type=int)
    p_ref_log.add_argument(
        "--outcome", required=True,
        choices=("refused", "passed", "timeout"))
    p_ref_log.add_argument("--files-read", default=None)
    p_ref_log.add_argument("--note", default=None)
    p_ref_list = ref_sub.add_parser(
        "list", help="list refusal-log entries with summary")
    p_ref_list.add_argument("datadir")
    p_ref_list.add_argument("--segment", default=None)
    p_ref_list.add_argument("--since", default=None)

    p_tl = sub.add_parser("timeline", help="timeline advancing switch")
    tl_sub = p_tl.add_subparsers(dest="timeline_cmd")
    p_tls = tl_sub.add_parser("status", help="print the timeline advancing state")
    p_tls.add_argument("datadir")
    p_tstop = tl_sub.add_parser("stop", help="stop the timeline")
    p_tstop.add_argument("datadir")
    p_tstop.add_argument("payload")
    p_tres = tl_sub.add_parser("resume", help="resume the timeline")
    p_tres.add_argument("datadir")

    return parser


def _command_name(args):
    if args.command == "segment":
        return "segment %s" % (args.segment_cmd or "")
    if args.command == "seed":
        return "seed %s" % (args.seed_cmd or "")
    if args.command == "perturb":
        return "perturb %s" % (args.perturb_cmd or "")
    if args.command == "params":
        return "params %s" % (args.params_cmd or "")
    if args.command == "compartment":
        return "compartment %s" % (args.compartment_cmd or "")
    if args.command == "behavior":
        return "behavior %s" % (args.behavior_cmd or "")
    if args.command == "refusal":
        return "refusal %s" % (args.refusal_cmd or "")
    if args.command == "timeline":
        return "timeline %s" % (args.timeline_cmd or "")
    if args.command == "clothing":
        return "clothing %s" % (args.clothing_cmd or "")
    if args.command == "cabin":
        return "cabin %s" % (args.cabin_cmd or "")
    if args.command == "dialogue":
        return "dialogue %s" % (args.dialogue_cmd or "")
    if args.command == "skeleton":
        return "skeleton %s" % (args.skeleton_cmd or "")
    return args.command or ""


def _arguments_summary(args):
    summary = {}
    for key, value in vars(args).items():
        if key in (
            "command",
            "segment_cmd",
            "seed_cmd",
            "perturb_cmd",
            "params_cmd",
            "compartment_cmd",
            "behavior_cmd",
            "timeline_cmd",
            "clothing_cmd",
            "cabin_cmd",
            "dialogue_cmd",
            "refusal_cmd",
        ):
            continue
        if value is None or value is False:
            continue
        if isinstance(value, list) and not value:
            continue
        summary[key] = value
    return summary


def _datadir_of(args):
    datadir = getattr(args, "datadir", None)
    if datadir:
        return datadir
    if getattr(args, "command", None) == "check" and getattr(args, "kind", None) not in STANDALONE_KINDS:
        return getattr(args, "first", None)
    return None


def _dispatch(args):
    cmd = args.command
    if cmd is None:
        raise EngineError("usage", "no command given")
    if cmd == "init":
        return run_init(args.datadir)
    if cmd == "new-save":
        return run_new_save(args.datadir, args.srcdir)
    if cmd == "import":
        return run_import(args.datadir, args.srcdir, args.mapping)
    if cmd == "segment":
        if args.segment_cmd == "open":
            return run_segment_open(args.datadir, args.segment)
        if args.segment_cmd == "close":
            return run_segment_close(args.datadir, args.closing, advance=args.advance)
        if args.segment_cmd == "set-direction":
            return run_segment_set_direction(args.datadir, args.direction)
        if args.segment_cmd == "beats":
            return run_segment_beats(args.datadir, args.beats)
        if args.segment_cmd == "script":
            return run_segment_script(args.datadir, args.steps)
        raise EngineError(
            "usage", "segment requires open, set-direction, beats, script or close"
        )
    if cmd == "seed":
        if args.seed_cmd == "screen":
            return run_seed_screen(args.datadir)
        if args.seed_cmd == "select":
            return run_seed_select(args.datadir, args.selected, args.executors)
        raise EngineError("usage", "seed requires screen or select")
    if cmd == "assemble":
        return run_assemble(
            args.datadir, args.character_id, args.grain_no, supersede=args.supersede
        )
    if cmd == "assemble-direction-inputs":
        return run_assemble_direction_inputs(args.datadir)
    if cmd == "freeze":
        return run_freeze(args.datadir, args.character_id, args.grain_no, args.intent)
    if cmd == "roll":
        return run_roll(args.datadir, args.character_id, args.odds)
    if cmd == "status":
        return run_status(args.datadir)
    if cmd == "verify":
        return run_verify(
            args.datadir, mode=args.mode, write_baseline=args.write_baseline
        )
    if cmd == "replan":
        return run_replan(args.datadir, args.record)
    if cmd == "day-refresh":
        return run_day_refresh(args.datadir, args.record)
    if cmd == "template":
        return run_template(args.kind, datadir=args.datadir)
    if cmd == "check":
        if args.kind in STANDALONE_KINDS:
            if args.second is not None:
                raise EngineError(
                    "usage", "check %s takes one file argument" % args.kind
                )
            return run_check(args.kind, None, args.first)
        if args.second is None:
            raise EngineError(
                "usage", "check %s takes <datadir> <file>" % args.kind
            )
        return run_check(args.kind, args.first, args.second)
    if cmd == "compartment":
        if args.compartment_cmd == "touch":
            return run_compartment_touch(args.datadir, args.payload)
        raise EngineError("usage", "compartment requires touch")
    if cmd == "perturb":
        if args.perturb_cmd == "add":
            return run_perturb_add(args.datadir, args.perturbation)
        if args.perturb_cmd == "list":
            return run_perturb_list(args.datadir)
        if args.perturb_cmd == "dismiss":
            return run_perturb_dismiss(args.datadir, args.id, args.reason)
        if args.perturb_cmd == "apply":
            return run_perturb_apply(
                args.datadir,
                args.id,
                args.rescript,
                day_path=args.day,
                appointments_path=args.appointments,
            )
        raise EngineError("usage", "perturb requires add, list, dismiss or apply")
    if cmd == "params":
        if args.params_cmd == "record":
            return run_params_record(args.datadir, args.record)
        if args.params_cmd == "facts":
            return run_params_facts(args.datadir, args.facts)
        if args.params_cmd == "precheck":
            return run_params_precheck(args.datadir)
        if args.params_cmd == "stimulus":
            return run_params_stimulus(args.datadir, args.stimulus)
        if args.params_cmd == "willingness":
            return run_params_willingness(args.datadir, args.request)
        if args.params_cmd == "checksum":
            return run_params_checksum(args.datadir, args.character_id)
        if args.params_cmd == "prolong":
            declarations = None
            if args.actors:
                declarations = []
                for part in args.actors.split(","):
                    actor_id, _, base_text = part.partition(":")
                    declarations.append((actor_id.strip(), int(base_text)))
                first_actor, first_base = declarations[0]
            elif args.actor is not None and args.base is not None:
                first_actor, first_base = args.actor, args.base
            else:
                raise EngineError(
                    "usage", "params prolong needs --actor/--base or --actors"
                )
            return run_params_prolong(
                args.datadir, args.segment_id, first_actor, first_base,
                declarations=declarations,
            )
        raise EngineError("usage", "params requires record, facts, precheck, stimulus, willingness, checksum or prolong")
    if cmd == "cast":
        if args.cast_cmd == "draw":
            return run_cast_draw(
                args.datadir, args.segment_id, args.scene, args.force
            )
        raise EngineError("usage", "cast requires draw")
    if cmd == "passby":
        if args.passby_cmd == "roll":
            return run_passby_roll(args.datadir, args.after_segment, args.boundary)
        raise EngineError("usage", "passby requires roll")
    if cmd == "abc":
        if args.abc_cmd == "show":
            from engine.progression import load_store as _load_prog

            table, sha = load_table(args.datadir)
            if table is None:
                raise EngineError("abc_table_invalid", "no abc.json in dataset")
            store = _load_prog(args.datadir)
            coordinates = store.get("coordinates") or {}
            return (
                {
                    "version": table.get("version"),
                    "table_sha256": sha,
                    "insiders": load_insiders(args.datadir),
                    "coordinates": coordinates,
                    "proven_classes": {
                        actor: proven_classes(table, per_a)
                        for actor, per_a in sorted(coordinates.items())
                    },
                    "next_rungs": {
                        actor: {
                            a: next_rung(
                                table, {"a": a, "b": c["b"], "c": c["c"]}
                            )
                            for a, c in sorted(per_a.items())
                        }
                        for actor, per_a in sorted(coordinates.items())
                    },
                    "axis_s_coordinates": store.get("axis_s_coordinates") or {},
                    "axis_z_coordinates": store.get("axis_z_coordinates") or {},
                    "scene_coordinates": store.get("scene_coordinates") or {},
                },
                {},
                None,
            )
        raise EngineError("usage", "abc requires show")
    if cmd == "behavior":
        if args.behavior_cmd == "add":
            return run_behavior_add(args.datadir, args.behavior)
        if args.behavior_cmd == "list":
            return run_behavior_list(args.datadir)
        if args.behavior_cmd == "settle":
            return run_behavior_settle(args.datadir, args.settlement)
        if args.behavior_cmd == "due":
            return run_behavior_due(args.datadir)
        raise EngineError("usage", "behavior requires add, list, settle or due")
    if cmd == "clothing":
        if args.clothing_cmd == "register-weather":
            import json as _json
            from pathlib import Path as _Path

            payload = _json.loads(_Path(args.file).read_text(encoding="utf-8"))
            return run_clothing_register_weather(args.datadir, payload)
        if args.clothing_cmd == "show":
            return run_clothing_show(args.datadir, args.person)
        raise EngineError("usage", "clothing requires register-weather or show")
    if cmd == "cabin":
        if args.cabin_cmd == "lock-status":
            return run_cabin_lock_status(args.datadir)
        if args.cabin_cmd == "acquire":
            return run_cabin_acquire(
                args.datadir, args.purpose, segment=args.segment,
                grain=args.grain, ttl_minutes=args.ttl_minutes,
                holder=args.holder)
        if args.cabin_cmd == "release":
            return run_cabin_release(args.datadir, args.task_id)
        if args.cabin_cmd == "force-open":
            return run_cabin_force_open(args.datadir, args.reason)
        raise EngineError(
            "usage", "cabin requires lock-status, acquire, release or force-open")
    if cmd == "dialogue":
        if args.dialogue_cmd == "record":
            return run_dialogue_record(args.datadir, args.file)
        if args.dialogue_cmd == "list":
            return run_dialogue_list(args.datadir, limit=args.limit)
    if cmd == "skeleton":
        from engine import skeleton as _skel
        if args.skeleton_cmd == "recent":
            return ({"recent_perceived_prose": _skel.recent_perceived_prose(
                args.datadir, limit=args.limit)}, {}, None)
        if args.skeleton_cmd == "render":
            import json as _json
            from pathlib import Path as _Path
            doc = _json.loads(_Path(args.file).read_text(encoding="utf-8"))
            return ({"perceived_prose": _skel.render_skeleton(doc)}, {}, None)
        raise EngineError("usage", "skeleton requires recent or render")
    if cmd == "self-knowledge":
        from engine import self_knowledge as _selfk
        if args.self_knowledge_cmd == "show":
            return ({"self_knowledge": _selfk.build_self_knowledge(
                args.datadir)}, {}, None)
        raise EngineError("usage", "self-knowledge requires show")
        raise EngineError("usage", "dialogue requires record or list")
    if cmd == "refusal":
        if args.refusal_cmd == "log":
            return run_refusal_log(
                args.datadir, args.segment, args.step, args.channel,
                args.attempt, args.outcome,
                files_read=args.files_read, note=args.note)
        if args.refusal_cmd == "list":
            return run_refusal_list(
                args.datadir, segment=args.segment, since=args.since)
        raise EngineError("usage", "refusal requires log or list")
    if cmd == "timeline":
        if args.timeline_cmd == "status":
            return run_timeline_status(args.datadir)
        if args.timeline_cmd == "stop":
            return run_timeline_stop(args.datadir, args.payload)
        if args.timeline_cmd == "resume":
            return run_timeline_resume(args.datadir)
        raise EngineError("usage", "timeline requires status, stop or resume")
    raise EngineError("usage", "unknown command %s" % cmd)


def _print_json(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    datadir = None
    command = " ".join(argv[:2]) if argv else ""
    arguments = {"argv": argv}
    try:
        args = parser.parse_args(argv)
        command = _command_name(args).strip()
        arguments = _arguments_summary(args)
        datadir = _datadir_of(args)
        if datadir and Path(datadir).exists():
            config_mod.bind(datadir)
        payload, hashes, extra = _dispatch(args)
        result = {"ok": True}
        result.update(payload)
        _print_json(result)
        if datadir:
            append_audit(datadir, command, arguments, "ok", hashes=hashes, data=extra)
        return 0 if result.get("ok", True) else 1
    except EngineError as e:
        _print_json({"ok": False, "error": e.code, "detail": e.detail})
        if datadir and Path(datadir).exists():
            append_audit(datadir, command, arguments, e.code, hashes={}, data=None)
        return 1
    except Exception as e:
        _print_json({"ok": False, "error": "internal", "detail": str(e)})
        if datadir and Path(datadir).exists():
            append_audit(datadir, command, arguments, "internal", hashes={}, data=None)
        return 1
