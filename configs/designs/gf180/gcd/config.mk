# gcd on gf180: not provided by ORFS 26Q4, ported by this study (see experiments/designs.md).
# Mirrors designs/sky130hd/gcd/config.mk and the gf180 conventions of designs/gf180/aes.
# Utilization: ORFS uses on average about 1.4x the sky130hd value on gf180 (aes 50/35,
# ibex 60/50, jpeg 80/50); 38 x 1.4 ~ 50.
export DESIGN_NAME = gcd
export PLATFORM    = gf180

export VERILOG_FILES = $(DESIGN_HOME)/src/$(DESIGN_NICKNAME)/gcd.v
export SDC_FILE      = $(dir $(DESIGN_CONFIG))constraint.sdc

# Adders degrade GCD
export ADDER_MAP_FILE :=

export CORE_UTILIZATION = 50
export TNS_END_PERCENT = 100
export SWAP_ARITH_OPERATORS = 1
export OPENROAD_HIERARCHICAL = 1

ifeq ($(USE_FILL),1)
export DESIGN_TYPE = CELL
else
export DESIGN_TYPE = CELL_NODEN
endif
