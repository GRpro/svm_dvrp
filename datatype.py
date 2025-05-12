import csv
from dataclasses import dataclass, field
from typing import List, Dict


@dataclass
class Location:
    id: str
    leave_at: int

    @classmethod
    def from_csv_field(cls, value: str):
        split = value.split('@')
        return cls(split[0], int(split[1]))

    def as_cpn(self):
        return f'{{id="{self.id}",leave_at={self.leave_at}}}'

    def to_csv_field(self) -> str:
        # Combine as id@leave_at
        return f"{self.id}@{self.leave_at}"


@dataclass
class Locations:
    locations: List[Location] = field(default_factory=list)

    def as_cpn(self):
        return "[" + ",".join(f'"{loc.as_cpn()}"' for loc in self.locations) + "]"

    @classmethod
    def from_csv_field(cls, value: str):
        # Remove brackets and split by comma
        stripped = value.strip()[1:-1]  # removes '[' and ']'
        return cls([Location.from_csv_field(c) for c in stripped.split(";") if c.strip()])

    def to_csv_field(self) -> str:
        # Join as [id@leave_at;id@leave_at]
        return "[" + ";".join(loc.to_csv_field() for loc in self.locations) + "]"


@dataclass
class VehicleState:
    vehicle_id: str
    capacity: int
    distance_travelled: int
    current_location: Location

    def as_cpn(self):
        return (
            f'{{id="{self.vehicle_id}",cap={self.capacity},'
            f'dist_trvl={self.distance_travelled},loc={self.current_location.as_cpn()}}}'
        )


@dataclass
class VehicleRoute:
    state: VehicleState
    locations: Locations
    timestamp: int = field(default=0)

    def as_cpn(self):
        locs_str = "[" + ",".join(loc.as_cpn() for loc in self.locations.locations) + "]"
        return f'({self.state.as_cpn()},{locs_str})'

    def as_cpn_ms(self):
        return f'1`{self.as_cpn()}@{self.timestamp}'


@dataclass
class VehicleRoutes:
    vehicle_routes: List[VehicleRoute]

    @classmethod
    def from_csv_fd(cls, f) -> 'VehicleRoutes':
        vehicle_routes: List[VehicleRoute] = []

        reader = csv.DictReader(f)
        for row in reader:
            state = VehicleState(
                vehicle_id=row["vehicle_id"],
                capacity=int(row["capacity"]),
                distance_travelled=int(row["distance_travelled"]),
                current_location=Location.from_csv_field(row["current_location"])
            )
            vehicle_routes.append(VehicleRoute(state=state, locations=Locations.from_csv_field(row["locations"])))

        return cls(vehicle_routes)

    def to_csv_fd(self, f):
        writer = csv.DictWriter(
            f,
            fieldnames=["vehicle_id", "capacity", "distance_travelled", "current_location", "locations"]
        )
        writer.writeheader()
        for vr in self.vehicle_routes:
            writer.writerow({
                "vehicle_id": vr.state.vehicle_id,
                "capacity": vr.state.capacity,
                "distance_travelled": vr.state.distance_travelled,
                "current_location": vr.state.current_location.to_csv_field(),
                "locations": vr.locations.to_csv_field()
            })

    def write_expected_vehicle_states(self, f):
        writer = csv.DictWriter(f, fieldnames=["vehicle_id", "location", "event", "time"])
        writer.writeheader()

        # Collect all records across all vehicles
        records = []
        for vr in self.vehicle_routes:
            all_locations = [vr.state.current_location] + vr.locations.locations
            for loc in all_locations:
                records.append({
                    "vehicle_id": vr.state.vehicle_id,
                    "location": loc.id,
                    "event": "started_drive",
                    "time": loc.leave_at
                })

        # Sort records by time
        records.sort(key=lambda x: x["time"])

        # Write sorted records
        for record in records:
            writer.writerow(record)

@dataclass
class ClientRequest:
    c_id: str
    r_time: int
    overflow: bool

    def as_cpn(self):
        return ("{"
                f'c_id="{self.c_id}",'
                f'r_time={self.r_time},'
                f'overflow={"true" if self.overflow else "false"}'
                "}")


@dataclass
class ClientRequests:
    client_requests: List[ClientRequest]

    @classmethod
    def from_csv_fd(cls, f) -> 'ClientRequests':
        client_requests: List[ClientRequest] = []

        reader = csv.DictReader(f)
        for row in reader:
            client_request = ClientRequest(
                c_id=row["client_id"],
                r_time=int(row["request_time"]),
                overflow=True if row["overflow"] == "true" else False,
            )
            client_requests.append(client_request)
        return cls(client_requests)


@dataclass
class VehicleRouteUpdate:
    vehicle_id: str
    locations: Locations

    def as_cpn(self):
        return f'{{id="{self.vehicle_id}",clients={self.locations.as_cpn()}}}'


@dataclass
class VehicleRouteUpdates:
    vehicle_route_updates: List[VehicleRouteUpdate]

    @classmethod
    def from_csv_fd(cls, f) -> 'VehicleRouteUpdates':
        updates: List[VehicleRouteUpdate] = []
        reader = csv.DictReader(f)
        for row in reader:
            update = VehicleRouteUpdate(
                vehicle_id=row["vehicle_id"],
                locations=Locations.from_csv_field(row["clients"])
            )
            updates.append(update)

        return cls(updates)


@dataclass
class DynamicRequestResult:
    ignored_client_requests: List[ClientRequest]
    new_routes: List[VehicleRoute]
    route_updates: List[VehicleRouteUpdate]
    free_vehicles: List[str]

    def as_cpn_ms(self) -> str:
        ignored_str = "[" + ",".join(cr.as_cpn() for cr in self.ignored_client_requests) + "]"
        free_str = "[" + ",".join(f'"{v}"' for v in self.free_vehicles) + "]"
        updates_str = "[" + ",".join(u.as_cpn() for u in self.route_updates) + "]"
        new_routes_str = "[" + ",".join(r.as_cpn() for r in self.new_routes) + "]"

        return (
            '1`{'
            f'ignored_clients={ignored_str},'
            f'free_vehicles={free_str},'
            f'route_updates={updates_str},'
            f'new_routes={new_routes_str}'
            '}'
        )


@dataclass(frozen=True)
class RouteKey:
    loc_from: str
    loc_to: str


@dataclass
class RouteMetadata:
    distance: int
    time: int


@dataclass
class Map:
    routes: Dict[RouteKey, RouteMetadata]

    @classmethod
    def from_csv_fd(cls, f) -> 'Map':
        routes: Dict[RouteKey, RouteMetadata] = {}
        reader = csv.DictReader(f)
        for row in reader:
            key = RouteKey(loc_from=row["from"], loc_to=row["to"])
            metadata = RouteMetadata(
                time=int(row["e_time"]),
                distance=int(row["e_dist"])
            )
            routes[key] = metadata

        return cls(routes=routes)
