from dataclasses import dataclass
from typing import List

from pyCPN import PyCPN
from pyEncodeDecode import stringEncode, stringDecode
import json
import os

port = 9999
conn = PyCPN()

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

def clients_param_file(day: int) -> str:
	return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_clients_{day}.txt")

def vehicles_param_file(day: int) -> str:
	return os.path.join(SCRIPT_DIR, "simulate", "model", f"param_batch_vehicles_{day}.txt")

@dataclass
class Route:
	vehicle_id: str
	cap: int
	dist_trvl: int
	loc: str
	points: List[str]
	start_time: int

	def as_cpn_ms(self):
		return f'1`({{id="{self.vehicle_id}",cap={self.cap},dist_trvl={self.dist_trvl},loc="{self.loc}"}},{json.dumps(self.points, separators=(",", ":"))})@{self.start_time}'



def routes_file_name(day: int) -> str:
    return f"batch_routes_day_{day}.txt"


def read_file(filename):
    with open(filename, "r") as f:
        return [line.strip() for line in f if line.strip()]


def distribute_clients(vehicle_ids, clients, start_time: int):
    """Distribute clients among vehicles in a round-robin fashion."""
    return [Route(
		vehicle_id=vid,
		cap=50,
		dist_trvl=0,
		loc="depot",
		points=[clients[i] for i in range(len(clients)) if i % len(vehicle_ids) == idx],
		start_time=start_time
	)
            for idx, vid in enumerate(vehicle_ids)]

def write_output(result_file: str, batch_routes: List[Route]):
    with open(result_file, "w") as f:
        f.writelines(f"{r.as_cpn_ms()}\n" for r in batch_routes)


def create_batch_routes_round_robin(day: int, current_time: int, start_time: int, end_time: int) -> str:
	file_name = routes_file_name(day)
	result_file = os.path.join(SCRIPT_DIR, "simulate", "model", routes_file_name(day))
	routes = distribute_clients(read_file(vehicles_param_file(day)), read_file(clients_param_file(day)), start_time)
	write_output(result_file, routes)
	return file_name


def server():
	while True:
		print("waiting ...")
		conn.accept(port)
		print("connection established")
		while True:
			command = stringDecode(conn.receive())
			if command == 'quit':
				conn.disconnect()
				break
			elif command.startswith('batch_routes'):
				args = command.split(";")

				if len(args) != 5:
					conn.send(stringEncode(f"invalid command '{command}'"))

				day_number = int(args[1])
				current_time = int(args[2])
				start_time = int(args[3])
				end_time = int(args[4])

				file_name = create_batch_routes_round_robin(day_number, current_time, start_time, end_time)
				conn.send(stringEncode(f"{file_name}"))
				print("routes command sent")
			else:
				conn.send(stringEncode(f"unknown command '{command}'"))

if __name__ == "__main__":
   server()
