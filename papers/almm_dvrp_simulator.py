
import random
from typing import List, Tuple, Dict, Optional

Location = str
VehicleID = str
Time = float
Distance = float

class State:
    def __init__(self, visited: set, vehicles: Dict[VehicleID, Tuple[Location, float]], available_customers: set, time: Time):
        self.visited = visited
        self.vehicles = vehicles
        self.available_customers = available_customers
        self.time = time

    def is_goal(self, all_customers: set):
        return self.visited == all_customers and all(v[0] == "depot" and v[1] == 0 for v in self.vehicles.values())

    def is_non_admissible(self, all_customers: set):
        return self.visited != all_customers and all(v[0] == "depot" and v[1] == 0 for v in self.vehicles.values()) and self.time > 0

    def clone(self):
        return State(set(self.visited), dict(self.vehicles), set(self.available_customers), self.time)

class ALMM_DVRP_Simulator:
    def __init__(self, customers: set, availability_rule: Dict[Location, List[Location]], distance_matrix: Dict[Tuple[Location, Location], Distance], vehicle_count: int = 3):
        self.customers = customers
        self.availability_rule = availability_rule
        self.distance_matrix = distance_matrix
        self.vehicles = {f"v{i}": ("depot", 0.0) for i in range(vehicle_count)}
        self.state = State(set(), dict(self.vehicles), set([c for c in customers if c in availability_rule.get("depot", [])]), 0.0)

    def get_available_decisions(self, state: State) -> Dict[VehicleID, Optional[Location]]:
        decisions = {}
        for vid, (loc, travel_left) in state.vehicles.items():
            if travel_left > 0:
                decisions[vid] = loc  # continue current travel
            else:
                options = state.available_customers - state.visited
                if options:
                    decisions[vid] = random.choice(list(options))
                else:
                    decisions[vid] = None  # wait
        return decisions

    def apply_decisions(self, state: State, decisions: Dict[VehicleID, Optional[Location]]) -> State:
        next_state = state.clone()
        travel_times = []

        for vid, decision in decisions.items():
            loc, travel_left = next_state.vehicles[vid]
            if travel_left > 0:
                travel_times.append(travel_left)
            elif decision:
                d = self.distance_matrix.get((loc, decision), float('inf'))
                travel_times.append(d)
            else:
                travel_times.append(float('inf'))

        finite_times = [t for t in travel_times if t < float('inf')]
        if not finite_times:
            return state  # no progress possible, halt simulation
        delta_time = min(finite_times)

        next_state.time += delta_time

        for vid, decision in decisions.items():
            loc, travel_left = next_state.vehicles[vid]
            if travel_left > 0:
                remaining = max(0.0, travel_left - delta_time)
                next_state.vehicles[vid] = (loc if remaining > 0 else "depot", remaining)
                if remaining == 0 and loc != "depot":
                    next_state.visited.add(loc)
                    new_avail = self.availability_rule.get(loc, [])
                    next_state.available_customers.update(new_avail)
            elif decision:
                d = self.distance_matrix.get((loc, decision), float('inf'))
                next_state.vehicles[vid] = (decision, max(0.0, d - delta_time))

        return next_state

    def simulate(self, max_steps: int = 100):
        current = self.state
        history = [current]

        for _ in range(max_steps):
            if current.is_goal(self.customers) or current.is_non_admissible(self.customers):
                break
            decisions = self.get_available_decisions(current)
            current = self.apply_decisions(current, decisions)
            history.append(current)

        return history

# Example usage (testing)
if __name__ == "__main__":
    customers = {"c1", "c2", "c3", "c4", "c5", "c6"}
    availability_rule = {
        "depot": ["c1", "c2", "c3"],
        "c1": ["c4"],
        "c2": ["c5"],
        "c3": ["c6"]
    }
    distance_matrix = {
        ("depot", "c1"): 5, ("c1", "depot"): 5,
        ("depot", "c2"): 6, ("c2", "depot"): 6,
        ("depot", "c3"): 4, ("c3", "depot"): 4,
        ("c1", "c4"): 3, ("c4", "c1"): 3,
        ("c2", "c5"): 2, ("c5", "c2"): 2,
        ("c3", "c6"): 7, ("c6", "c3"): 7,
        ("c4", "depot"): 6, ("c5", "depot"): 5, ("c6", "depot"): 4
    }

    sim = ALMM_DVRP_Simulator(customers, availability_rule, distance_matrix)
    trajectory = sim.simulate()

    for step, s in enumerate(trajectory):
        print(f"Step {step} @ time {s.time}:")
        print(f"  Visited: {s.visited}")
        print(f"  Vehicles: {s.vehicles}")
        print(f"  Available: {s.available_customers}")
        print()
