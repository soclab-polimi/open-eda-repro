// Simple Verilog example
module example (
    input wire clk,
    input wire rst,
    output reg [3:0] counter
);

always @(posedge clk or posedge rst) begin
    if (rst)
        counter <= 4'b0000;
    else
        counter <= counter + 1;
end

endmodule