from cpnpy.cpn.colorsets import ColorSetParser
from cpnpy.cpn.cpn_imp import CPN, Place, Transition, Arc, Marking, EvaluationContext

# Define color sets
cs_defs = "colset INT = int timed;"
parser = ColorSetParser()
colorsets = parser.parse_definitions(cs_defs)
int_set = colorsets["INT"]

# Create places and a transition
p_in = Place("P_In", int_set)
p_out = Place("P_Out ", int_set)
t = Transition("T", guard="x > 0", variables=["x"], transition_delay=1)

# Create arcs : consume ’x’ from P_In , produce ’x+1 ’ in P_Out after 2 time units
arc_in = Arc(p_in, t, "x")
arc_out = Arc(t, p_out, " double (x) @+2")

# Build the net
cpn = CPN()
cpn.add_place(p_in)
cpn.add_place(p_out)
cpn.add_transition(t)
cpn.add_arc(arc_in)
cpn.add_arc(arc_out)

# Create a marking
marking = Marking()
marking.set_tokens("P_In", [1, -1])  # both at time 0

# Evaluation context with a user - defined function
user_code = "def double(n): return n*2"
context = EvaluationContext(user_code=user_code)

print(" Initial marking :")
print(marking)

# Check enabling
print("Is T enabled ?", cpn.is_enabled(t, marking, context))
# True , because x=1 is a positive token .

# Fire the transition
cpn.fire_transition(t, marking, context)
print(" After firing T:")
print(marking)
# Token (1) is consumed from P_In , token 2 ( double (1) ) is added to P_Out with
# timestamp = global_clock + 1 ( transition_delay ) + 2 ( arc delay ) = 3

# Advance time
cpn.advance_global_clock(marking)
print(" After advancing clock :", marking.global_clock)
# global_clock = 3
