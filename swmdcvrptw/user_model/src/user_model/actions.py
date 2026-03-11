
from .logic import update_client_states

def set_state_action(c_st, c_sts, env):
    new_states, updated = update_client_states(c_st, c_sts)

    metric = {
        "c_id": updated["id"],
        "cap": updated["cap"],
        "time": env["time"](),
    }

    env["metric_client_state"].append(metric)
    return new_states