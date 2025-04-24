import csv
from dataclasses import dataclass, field
from typing import List, Dict


@dataclass
class Location:
    id: str
    leave_at: int

    def as_cpn(self):
        return f'{{id="{self.id}",leave_at={self.leave_at}}}'

    @classmethod
    def from_csv_field(cls, value: str):
        split = value.split('@')
        return cls(split[0], int(split[1]))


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
