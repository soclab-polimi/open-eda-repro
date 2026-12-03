import random

import pytest

from eda_repro.designs import DesignInfo, design_info, parse_printed
from eda_repro.perturbations import Perturbation, PerturbationError
from eda_repro.perturbations.apply import prepare, scale_clock
from eda_repro.perturbations.equivalence import equivalence_script
from eda_repro.perturbations.verilog import (
    VerilogRewriteError,
    rename_signals,
    reorder_modules,
    tokenize,
)

SRC = """`define WIDTH 8
// top
module top (input wire clk, input wire [7:0] a, output wire [7:0] y);
  wire [7:0] t, u;
  reg  [7:0] acc;
  wire [7:0] mem [0:3];
  sub inst (.a(t), .y(u));
  assign t = a ^ acc;
  assign y = u;
  always @(posedge clk) begin
    acc <= t; // acc update
    $display("acc=%d", acc);
  end
endmodule

module sub (a, y);
  input [7:0] a;
  output [7:0] y;
  wire [7:0] display;
  assign display = ~a;
  assign y = display;
endmodule
"""


def renamed(src=SRC, seed=1):
    return rename_signals(src, random.Random(seed))


def test_tokenizer_round_trip():
    assert "".join(t.text for t in tokenize(SRC)) == SRC


def test_rename_internal_signals_only():
    text, mapping = renamed()
    assert set(mapping["top"]) == {"t", "u", "acc"}  # not ports, not the array
    assert set(mapping["sub"]) == {"display"}  # a, y are ports
    assert ".a(" in text and ".y(" in text  # named connections untouched
    assert "$display" in text  # system task untouched
    assert "mem [0:3]" in text
    assert "// acc update" in text  # comments untouched


def test_rename_is_deterministic_and_seeded():
    assert renamed(seed=3) == renamed(seed=3)
    assert renamed(seed=3)[0] != renamed(seed=4)[0]


def test_names_used_in_macros_are_not_renamed():
    src = "`define PICK t\n" + SRC
    _, mapping = renamed(src)
    assert "t" not in mapping["top"]


def test_module_with_include_is_skipped():
    src = 'module m (input a, output y);\n  wire w;\n  `include "x.v"\n  assign y = w;\nendmodule\n'
    _, mapping = renamed(src)
    assert mapping["m"] == {}


def test_reorder_keeps_all_modules():
    src = SRC.replace("`define WIDTH 8\n", "")
    text, order = reorder_modules(src, random.Random(0))
    assert order == ["sub", "top"]
    assert text.index("module sub") < text.index("module top")
    assert sorted(text.split()) == sorted(src.split())


def test_reorder_refuses_directives_between_modules():
    src = "module a; endmodule\n`ifdef X\nmodule b; endmodule\n`endif\n"
    with pytest.raises(VerilogRewriteError, match="directive"):
        reorder_modules(src, random.Random(0))


def test_perturbation_parse_and_ids():
    assert Perturbation.parse("rename:3").id == "rename-003"
    assert Perturbation.parse("clock:-0.01").id == "clock-0.01"
    assert Perturbation.parse("utilization:+1").cls == "B"
    assert Perturbation.parse("none").cls == "reference"
    with pytest.raises(PerturbationError):
        Perturbation.parse("rename")
    with pytest.raises(PerturbationError):
        Perturbation.parse("magic:1")


def test_scale_clock():
    sdc = "set clk_name core_clock\nset clk_period 1.1\ncreate_clock -period $clk_period\n"
    new, old, value = scale_clock(sdc, -0.01)
    assert (old, value) == (1.1, 1.089) and "set clk_period 1.089\n" in new
    new, _, value = scale_clock(sdc, 0.01, period=1.7)
    assert value == 1.717 and "set clk_period 1.717\n" in new
    for bad in (
        "create_clock -period 5\ncreate_clock -period 6",
        "set clk_period 1\nset clk_period 2",
    ):
        with pytest.raises(PerturbationError):
            scale_clock(bad, 0.01)


def test_scale_clock_literal_period():
    sdc = (
        "create_clock [get_ports clk_i] -name core_clock -period 6 -waveform {0 3}\n"
        "create_clock -name vclk -period 6\n"
    )
    new, old, value = scale_clock(sdc, 0.0, period=3.0)
    assert (old, value) == (6.0, 3.0)
    assert new.count("-period 3\n") == 1 and "-period 3 -waveform {0 1.5}" in new
    with pytest.raises(PerturbationError):
        scale_clock("create_clock -period 6 -waveform {0 2}", 0.01)


def test_prepare_with_case_clock(design, tmp_path):
    info, orig = design
    seed = prepare(Perturbation("seed", seed=3), info, orig, tmp_path / "a", "orfs-default", 1.5)
    assert seed.make_variables["SDC_FILE"] == "/inputs/constraint.sdc"
    assert (tmp_path / "a/constraint.sdc").read_text() == "set clk_period 1.5\n"
    none = prepare(Perturbation(), info, orig, tmp_path / "b", "orfs-default", 1.5)
    assert none.make_variables == {"SDC_FILE": "/inputs/constraint.sdc"}
    clock = prepare(Perturbation("clock", value=0.01), info, orig, tmp_path / "c", "fixed", 1.5)
    assert (tmp_path / "c/constraint.sdc").read_text() == "set clk_period 1.515\n"
    assert clock.make_variables["SDC_FILE"] == "/inputs/constraint.sdc"


@pytest.fixture
def design(tmp_path):
    orig = tmp_path / "orig"
    orig.mkdir()
    (orig / "top.v").write_text(SRC.replace("`define WIDTH 8\n", ""))
    (orig / "constraint.sdc").write_text("set clk_period 2.0\n")
    info = DesignInfo("top", ("/flow/src/top.v",), (), "/flow/sky/constraint.sdc", 40.0, "")
    return info, orig


def test_prepare_class_b_and_seed(design, tmp_path):
    info, orig = design
    ref = {"GPL_RANDOM_SEED": "1", "GRT_SEED": "1", "OR_SEED": "1"}
    clock = prepare(Perturbation("clock", value=0.005), info, orig, tmp_path / "in1")
    assert clock.make_variables == {**ref, "SDC_FILE": "/inputs/constraint.sdc"}
    assert "2.01" in (tmp_path / "in1" / "constraint.sdc").read_text()
    util = prepare(Perturbation("utilization", value=-1), info, orig, tmp_path / "in2")
    assert util.make_variables == {**ref, "CORE_UTILIZATION": "39"}
    seed = prepare(Perturbation("seed", seed=7), info, orig, tmp_path / "in3")
    assert seed.make_variables == {"GPL_RANDOM_SEED": "7", "GRT_SEED": "7", "OR_SEED": "7"}


def test_every_run_is_seeded_except_unseeded(tmp_path):
    ref = {"GPL_RANDOM_SEED": "1", "GRT_SEED": "1", "OR_SEED": "1"}
    assert prepare(Perturbation(), None, tmp_path, tmp_path / "a").make_variables == ref
    assert prepare(Perturbation("unseeded"), None, tmp_path, tmp_path / "b").make_variables == {}
    with pytest.raises(PerturbationError, match="reference seed"):
        prepare(Perturbation("seed", seed=1), None, tmp_path, tmp_path / "c")


def test_prepare_rename_writes_variant_and_needs_equivalence(design, tmp_path):
    info, orig = design
    p = prepare(Perturbation("rename", seed=2), info, orig, tmp_path / "in")
    assert p.needs_equivalence and p.rtl_files == ["/inputs/rtl/top.v"]
    assert p.make_variables["VERILOG_FILES"] == "/inputs/rtl/top.v"
    assert (tmp_path / "in" / "rtl" / "top.v").read_text() != (orig / "top.v").read_text()


def test_rtl_perturbation_rejects_systemverilog(design, tmp_path):
    info, orig = design
    sv = DesignInfo("top", ("/x/a.sv",), (), info.sdc_file, 40.0, "slang")
    with pytest.raises(PerturbationError, match="Verilog-2005"):
        prepare(Perturbation("rename", seed=1), sv, orig, tmp_path / "in")


def test_equivalence_script_restores_names():
    info = DesignInfo("top", ("/flow/src/top.v",), ("/inc",), "/x.sdc", 40.0, "")
    script = equivalence_script(info, ["/inputs/rtl/top.v"], {"top": {"t": "s_01"}})
    assert "read_verilog -I/inc /flow/src/top.v" in script
    assert "cd top\nrename \\s_01 \\t\ncd .." in script
    assert script.strip().endswith("equiv_status -assert")


def test_parse_printed_design_variables():
    out = "VERILOG_FILES: /a.v /b.v\nSDC_FILE: /c.sdc\nCORE_UTILIZATION: 50\nDESIGN_NAME: t\n"
    info = design_info(parse_printed(out))
    assert info.verilog_files == ("/a.v", "/b.v") and info.core_utilization == 50.0
    assert info.is_verilog2005


def test_function_locals_and_genvars_are_not_renamed():
    src = """module m (input [3:0] a, output [3:0] y);
  wire [3:0] w;
  genvar g;
  function [3:0] f;
    input [3:0] x;
    reg [3:0] tmp;
    begin tmp = x + 1; f = tmp; end
  endfunction
  assign w = f(a);
  assign y = w;
endmodule
"""
    _, mapping = renamed(src)
    assert mapping["m"].keys() == {"w"}


def test_single_seed_kinds_change_one_variable(tmp_path):
    out = prepare(Perturbation("seed_grt", seed=5), None, tmp_path, tmp_path)
    assert out.make_variables == {"GPL_RANDOM_SEED": "1", "GRT_SEED": "5", "OR_SEED": "1"}
    assert Perturbation.parse("seed_or:3").id == "seed_or-003"
    with pytest.raises(PerturbationError):
        prepare(Perturbation("seed_gpl", seed=1), None, tmp_path, tmp_path)


def test_copy_from_image_reads_mounted_files_from_host(tmp_path):
    from eda_repro.designs import copy_from_image
    from eda_repro.executor import Mount

    host = tmp_path / "designs"
    (host / "gf180" / "gcd").mkdir(parents=True)
    (host / "gf180" / "gcd" / "constraint.sdc").write_text("set clk_period 1.1\n")
    dest = tmp_path / "out"
    # every path is under the mount: the image (and docker) is never touched
    copy_from_image(
        None,
        "img",
        "linux/amd64",
        ["/study-designs/gf180/gcd/constraint.sdc"],
        dest,
        [Mount(host, "/study-designs", read_only=True)],
    )
    assert (dest / "constraint.sdc").read_text() == "set clk_period 1.1\n"


def test_orfs_default_seeding_never_sets_grt_seed(tmp_path):
    def variables(p, name):
        return prepare(p, None, tmp_path, tmp_path / name, "orfs-default").make_variables

    assert variables(Perturbation(), "a") == {}
    assert variables(Perturbation("unseeded"), "b") == {}
    assert variables(Perturbation("seed", seed=4), "c") == {"GPL_RANDOM_SEED": "4", "OR_SEED": "4"}
    assert variables(Perturbation("seed_gpl", seed=4), "d") == {"GPL_RANDOM_SEED": "4"}
    with pytest.raises(PerturbationError, match="randomized"):
        variables(Perturbation("seed_grt", seed=4), "e")
    with pytest.raises(PerturbationError, match="seeding"):
        prepare(Perturbation(), None, tmp_path, tmp_path / "f", "random")
