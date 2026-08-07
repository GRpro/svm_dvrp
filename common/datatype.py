import csv
from dataclasses import dataclass, field
from typing import List, Dict, Optional


def _clean_cpn_token(s: str) -> str:
    s = s.strip()
    if '`' in s:
        s = s.split('`', 1)[1].strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        s = s[1:-1]
    return s


def _split_top_level(s: str, sep: str = ',') -> List[str]:
    parts: List[str] = []
    current = ""
    depth = 0
    for char in s:
        if char in '{[(':
            depth += 1
        elif char in '}])':
            depth -= 1
        if char == sep and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return parts


def _parse_location_record(record_str: str) -> 'Location':
    record_str = _clean_cpn_token(record_str)
    while record_str.startswith('{') and record_str.endswith('}'):
        record_str = record_str[1:-1].strip()
    fields = {}
    for part in _split_top_level(record_str):
        part = part.strip()
        if not part or '=' not in part:
            continue
        key, value = part.split('=', 1)
        fields[key.strip()] = _clean_cpn_token(value.strip())
    return Location(id=fields["id"], leave_at=int(fields["leave_at"]))


def _parse_vehicle_state_record(record_str: str) -> 'VehicleState':
    record_str = _clean_cpn_token(record_str)
    while record_str.startswith('{') and record_str.endswith('}'):
        record_str = record_str[1:-1].strip()
    fields: Dict[str, str] = {}
    loc_record = None
    for part in _split_top_level(record_str):
        part = part.strip()
        if not part or '=' not in part:
            continue
        key, value = part.split('=', 1)
        key = key.strip()
        value = value.strip()
        if key == "loc":
            loc_record = value
        else:
            fields[key] = _clean_cpn_token(value)
    if loc_record is None:
        raise ValueError("vehicle state record missing loc field")
    return VehicleState(
        vehicle_id=fields["id"],
        capacity=int(fields["cap"]),
        distance_travelled=int(fields["dist_trvl"]),
        current_location=_parse_location_record(loc_record),
    )


def _parse_locations_list(list_str: str) -> 'Locations':
    list_str = list_str.strip()
    if not list_str.startswith('[') or not list_str.endswith(']'):
        raise ValueError(f"expected locations list, got: {list_str[:40]}...")
    inner = list_str[1:-1].strip()
    if not inner:
        return Locations(locations=[])
    locations: List[Location] = []
    current = ""
    depth = 0
    for char in inner:
        if char == '{':
            depth += 1
        elif char == '}':
            depth -= 1
        if char == ',' and depth == 0:
            if current.strip():
                locations.append(_parse_location_record(current))
            current = ""
        else:
            current += char
    if current.strip():
        locations.append(_parse_location_record(current))
    return Locations(locations=locations)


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
class CollectionWindow:
    start_time: int
    end_time: int

@dataclass
class CollectionWindows:
    collection_windows: List[CollectionWindow]

    @classmethod
    def from_csv_fd(cls, f) -> 'CollectionWindows':
        collection_windows: List[CollectionWindow] = []
        reader = csv.DictReader(f)
        for row in reader:
            window = CollectionWindow(
                start_time=int(row["start_time"]),
                end_time=int(row["end_time"])
            )
            collection_windows.append(window)
        return cls(collection_windows=collection_windows)

@dataclass
class ClientContractWindow:
    start_time: int
    end_time: int
    num_collections: int

@dataclass
class ClientContract:
    client_id: str
    collection_windows: List[ClientContractWindow]
    capacity_per_collection: int  # units

    @classmethod
    def as_cpn(cls, client_id: str, windows: List[ClientContractWindow], capacity_per_collection: int):
        windows_str = "[" + ",".join(f'{{start={w.start_time},end={w.end_time},num_col={w.num_collections}}}' for w in windows) + "]"
        return f'{{c_id="{client_id}",windows={windows_str},cap_per_col={capacity_per_collection}}}'

@dataclass
class ClientContracts:
    contracts: List[ClientContract]

    @classmethod
    def from_csv_fd(cls, f) -> 'ClientContracts':
        """
        Example format:
        client_id,collection_windows,capacity_per_collection
        c1,"[{start=0,end=3600,num_col=2};{start=7200,end=10800,num_col=1}]",5
        c2,"[{start=0,end=7200,num_col=3}]",10
        """
        contracts: List[ClientContract] = []
        reader = csv.DictReader(f)
        for row in reader:
            windows = []
            windows_str = row["collection_windows"].strip()[1:-1]
            for w in windows_str.split(";"):
                if w.strip():
                    parts = w.strip()[1:-1].split(",")
                    start = int(parts[0].split("=")[1])
                    end = int(parts[1].split("=")[1])
                    num_col = int(parts[2].split("=")[1])
                    windows.append(ClientContractWindow(start_time=start, end_time=end, num_collections=num_col))
            contract = ClientContract(
                client_id=row["client_id"],
                collection_windows=windows,
                capacity_per_collection=int(row["capacity_per_collection"])
            )
            contracts.append(contract)
        return cls(contracts)

    def to_csv_fd(self, f):
        writer = csv.DictWriter(
            f,
            fieldnames=["client_id", "collection_windows", "capacity_per_collection"]
        )
        writer.writeheader()
        for contract in self.contracts:
            windows_str = "[" + ";".join(f'{{start={w.start_time},end={w.end_time},num_col={w.num_collections}}}' for w in contract.collection_windows) + "]"
            writer.writerow({
                "client_id": contract.client_id,
                "collection_windows": windows_str,
                "capacity_per_collection": contract.capacity_per_collection
            })


@dataclass
class VehicleContract:
    vehicle_id: str
    capacity: int  # units (kept for future volume modeling; not used directly here)
    max_working_time: int  # seconds for depot -> depot
    min_rest_time_between_working_periods: int  # seconds
    max_collections_per_working_period: int  # NEW: max #collections per working period (<=0 => unlimited)


@dataclass
class VehicleContracts:
    vehicle_contracts: List[VehicleContract]

    @classmethod
    def from_csv_fd(cls, f, capacity: int) -> 'VehicleContracts':
        """
        Example format:
        vehicle_id,max_working_time,min_rest_time_between_working_periods,max_collections_per_working_period
        v1,28800,7200,10
        v2,28800,7200,10
        """
        contracts: List[VehicleContract] = []
        reader = csv.DictReader(f)
        for row in reader:
            contract = VehicleContract(
                vehicle_id=row["vehicle_id"],
                capacity=capacity,
                max_working_time=int(row["max_working_time"]),
                min_rest_time_between_working_periods=int(row["min_rest_time_between_working_periods"]),
                max_collections_per_working_period=int(row["max_collections_per_working_period"])
            )
            contracts.append(contract)
        return cls(contracts)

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
    version: int = field(default=0)

    @classmethod
    def new(self, id: str, location: Location, future_locations: List[Location]):
        return self(
            state=VehicleState(
                vehicle_id=id,
                capacity=0,
                distance_travelled=0,
                current_location=location
            ),
            locations=Locations(locations=future_locations)
        )

    def id(self) -> str:
        return self.state.vehicle_id

    def loc(self) -> Location:
        return self.state.current_location

    def future_locs(self) -> List[Location]:
        return self.locations.locations

    def as_cpn(self):
        locs_str = "[" + ",".join(loc.as_cpn() for loc in self.locations.locations) + "]"
        return f'({self.state.as_cpn()},{locs_str},{self.version})'

    def as_cpn_ms(self):
        return f'1`{self.as_cpn()}@{self.timestamp}'

    @classmethod
    def from_cpn_ms(cls, line: str) -> 'VehicleRoute':
        line = line.strip()
        if not line:
            raise ValueError("empty vehicle route line")

        if '`' in line:
            line = line.split('`', 1)[1].strip()

        if '@' in line:
            val_str, ts_str = line.rsplit('@', 1)
            timestamp = int(ts_str.strip())
        else:
            val_str = line
            timestamp = 0

        val_str = val_str.strip()
        if not val_str.startswith('(') or not val_str.endswith(')'):
            raise ValueError(f"expected product tuple, got: {val_str[:40]}...")
        inner = val_str[1:-1].strip()
        parts = _split_top_level(inner)
        if len(parts) != 3:
            raise ValueError(f"expected 3 product fields, got {len(parts)}")

        state = _parse_vehicle_state_record(parts[0])
        locations = _parse_locations_list(parts[1])
        version = int(_clean_cpn_token(parts[2]))

        return cls(
            state=state,
            locations=locations,
            timestamp=timestamp,
            version=version,
        )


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
            vehicle_routes.append(VehicleRoute(state=state, locations=Locations.from_csv_field(row["locations"]),version=int(row["version"])))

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
class DynamicClientRequest:
    client_request: ClientRequest
    attempt: int

    def as_cpn(self):
        return f'({self.client_request.as_cpn()},{self.attempt})'

@dataclass
class DynamicClientRequests:
    client_requests: List[DynamicClientRequest]

    @classmethod
    def from_csv_fd(cls, f) -> 'DynamicClientRequests':
        client_requests: List[DynamicClientRequest] = []

        reader = csv.DictReader(f)
        for row in reader:
            client_request = ClientRequest(
                c_id=row["client_id"],
                r_time=int(row["request_time"]),
                overflow=True if row["overflow"] == "true" else False,
            )
            attempt = int(row["attempt"])
            client_requests.append(DynamicClientRequest(client_request=client_request, attempt=attempt))
        return cls(client_requests)

@dataclass
class VehicleRouteUpdate:
    id: str
    after_location: Location
    updated_locations: List[Location]
    expected_version: int

    def as_cpn(self):
        locs_str = "[" + ",".join(loc.as_cpn() for loc in self.updated_locations) + "]"
        return (
            f'{{v_id="{self.id}",after_loc={self.after_location.as_cpn()},'
            f'updated_locs={locs_str},expected_version={self.expected_version}}}'
        )

@dataclass
class RouteUpdateGroup:
    updates: List[VehicleRouteUpdate]
    # TODO, we can remove related_requests, they are already available in CPN
    related_requests: List[DynamicClientRequest]

    def as_cpn(self):
        updates_str = "[" + ",".join(u.as_cpn() for u in self.updates) + "]"
        requests_str = "[" + ",".join(cr.as_cpn() for cr in self.related_requests) + "]"
        return (
            '{'
            f'route_updates={updates_str},'
            f'related_requests={requests_str}'
            '}'
        )

    @classmethod
    def from_csv_fd(cls, f) -> 'RouteUpdateGroup':
        updates: List[VehicleRouteUpdate] = []
        related_requests: List[DynamicClientRequest] = []

        reader = csv.DictReader(f)
        for row in reader:
            after_location = Location.from_csv_field(row["after_location"])
            updated_locations = [Location.from_csv_field(loc) for loc in row["updated_locations"].strip()[1:-1].split(";") if loc.strip()]
            update = VehicleRouteUpdate(
                id=row["vehicle_id"],
                after_location=after_location,
                updated_locations=updated_locations,
                expected_version=int(row["expected_version"])
            )
            updates.append(update)

            if row["related_client_id"]:
                client_request = ClientRequest(
                    c_id=row["related_client_id"],
                    r_time=int(row["related_request_time"]),
                    overflow=True if row["related_overflow"] == "true" else False,
                )
                attempt = int(row["related_attempt"])
                related_requests.append(DynamicClientRequest(client_request=client_request, attempt=attempt))

        return cls(updates=updates, related_requests=related_requests)

# Stable Apply OCC reject reasons (whole-group reject).
APPLY_FAIL_VERSION_MISMATCH = "version_mismatch"
APPLY_FAIL_MISSING_VEHICLE = "missing_vehicle"
APPLY_FAIL_LOST_ANCHOR = "lost_anchor"


@dataclass
class RouteUpdateResult:
    vehicle_routes: VehicleRoutes
    retried_requests: List[DynamicClientRequest]
    # None on success; one of APPLY_FAIL_* when the whole group is rejected.
    fail_reason: Optional[str] = None

    def as_cpn_ms(self) -> str:
        routes_str = "[" + ",".join(vr.as_cpn() for vr in self.vehicle_routes.vehicle_routes) + "]"
        requests_str = "[" + ",".join(cr.as_cpn() for cr in self.retried_requests) + "]"
        return (
            '1`('
            f'{routes_str},'
            f'{requests_str}'
            ')'
        )


@dataclass
class DynamicRequestResult:
    ignored_client_requests: List[DynamicClientRequest]
    route_update_group: Optional[RouteUpdateGroup]

    def as_cpn_ms(self) -> str:
        ignored_str = "[" + ",".join(cr.as_cpn() for cr in self.ignored_client_requests) + "]"
        updates_str = "[" + (self.route_update_group.as_cpn() if self.route_update_group else "") + "]"

        return (
            '1`{'
            f'ignored_requests={ignored_str},'
            f'route_updates={updates_str}'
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

    def lookup(self, from_id: str, to_id: str) -> Optional[RouteMetadata]:
        return self.routes.get(RouteKey(from_id, to_id))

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

@dataclass
class RouteStates:
    route_states: Dict[int, Map]

    @classmethod
    def from_csv_fd(cls, f) -> 'RouteStates':
        route_states: Dict[int, Map] = {}
        reader = csv.DictReader(f)
        for row in reader:
            time_s = int(row["time_s"])
            if time_s not in route_states:
                route_states[time_s] = Map(routes={})
            key = RouteKey(loc_from=row["from"], loc_to=row["to"])
            metadata = RouteMetadata(
                time=int(row["duration_traffic_s"]),
                distance=int(row["distance_m"])
            )
            route_states[time_s].routes[key] = metadata

        return cls(route_states=route_states)


import hashlib

def init_collection_windows(out_path: str) -> List[CollectionWindow]:
    H = 3600
    windows: List[CollectionWindow] = []
    # Day 1: [0, 8h)
    windows.append(CollectionWindow(0, 8 * H))

    # Days 2..7:
    # 2nd window: [22h, 24h + 8h)
    # 3rd window: [24h + 22h, 24h + 24h + 8h)
    # ...
    start = 22 * H
    end = 24 * H + 8 * H
    for _ in range(6):  # windows 2..7
        windows.append(CollectionWindow(start, end))
        start += 24 * H
        end += 24 * H

    with open(out_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["start_time", "end_time"])
        w.writerows((window.start_time, window.end_time) for window in windows)
    return windows


def init_client_contracts(out_path: str, client_ids: List[str]) -> List[ClientContract]:
    DAY = 24 * 60 * 60
    WEEK = 7 * DAY

    def _stable_day_seed(client_id: str) -> int:
        """Stable 0..6 day seed from client_id (independent of Python hash randomization)."""
        h = hashlib.sha1(client_id.encode("utf-8")).digest()
        return int.from_bytes(h[:4], "big") % 7

    def _distributed_days(start_day: int, k_days: int) -> List[int]:
        """
        Pick k distinct days in 0..6 starting at start_day, spaced about evenly.
        Uses step ≈ round(7/k).
        """
        step = max(1, round(7 / k_days))
        chosen = []
        seen = set()
        i = 0
        while len(chosen) < k_days and i < 20:  # hard cap to be safe
            d = (start_day + i * step) % 7
            if d not in seen:
                chosen.append(d)
                seen.add(d)
            i += 1
        # If rounding caused duplicates and we didn’t fill, sweep forward by +1 until filled.
        j = 0
        while len(chosen) < k_days:
            d = (start_day + j) % 7
            if d not in seen:
                chosen.append(d)
                seen.add(d)
            j += 1
        return sorted(chosen)

    def make_weekly_contracts_two_per_day_four_days(
            clients: List[str],
            capacity_per_collection: int,
            week_start_epoch: int = 0,
    ) -> List[ClientContract]:
        """
        For each client:
          - choose 4 distinct days in the week (deterministically from client_id),
          - add a full-day window [00:00, 24:00) for each chosen day,
          - set num_collections=2 in each window.
        """
        out: List[ClientContract] = []
        for cid in clients:
            start_day = _stable_day_seed(cid)
            days = _distributed_days(start_day, k_days=4)
            windows = [
                ClientContractWindow(
                    start_time=week_start_epoch + d * DAY,
                    end_time=week_start_epoch + (d + 1) * DAY,
                    num_collections=2,
                )
                for d in days
            ]
            out.append(ClientContract(
                client_id=cid,
                collection_windows=windows,
                capacity_per_collection=capacity_per_collection,
            ))
        return out

    client_contracts = ClientContracts(make_weekly_contracts_two_per_day_four_days(client_ids, 4000))
    with open(out_path, "w", newline="") as f:
        client_contracts.to_csv_fd(f)

    return client_contracts.contracts


def get_client_ids(locations_file: str) -> List[str]:
    with open(locations_file, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        return [row["name"] for row in reader if row["name"] != "depot" and row["name"] != "unload"]
