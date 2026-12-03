# gcd on gf180, ported by this study. Copy of designs/sky130hd/gcd/constraint.sdc (ORFS 26Q4):
# ORFS uses on gf180 about the same clock period as on sky130hd (aes 3/3.6, ibex 8/8, jpeg 6/5).
current_design gcd

set clk_name core_clock
set clk_port_name clk
set clk_period 1.1
set clk_io_pct 0.2

set clk_port [get_ports $clk_port_name]

create_clock -name $clk_name -period $clk_period $clk_port
set clk_io_name vclk_$clk_name
create_clock -name $clk_io_name -period $clk_period
set_clock_latency 0.290 [get_clocks $clk_name]
set_clock_latency 0.290 [get_clocks $clk_io_name]

set non_clock_inputs [all_inputs -no_clocks]

set_input_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name $non_clock_inputs
set_output_delay [expr $clk_period * $clk_io_pct] -clock $clk_io_name [all_outputs]
