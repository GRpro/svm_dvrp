import csv

def load_clients_from_csv(file_path):
    clients = []
    with open(file_path, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            name = row['name']
            if name.startswith('c'):  # only include clients c1, c2, ...
                clients.append(name)
    return clients

def generate_capacity_growth(locations_file, output_file, client_params, duration=3 * 7 * 86400):
    clients = load_clients_from_csv(locations_file)

    # Initialize client capacities and times
    client_caps = {client: client_params.get(client, {'initial_capacity': 0})['initial_capacity'] for client in clients}
    client_times = {client: 0 for client in clients}
    client_periods = {client: client_params.get(client, {'period': 3600})['period'] for client in clients}

    lines = []

    while any(client_times[c] <= duration for c in clients):
        for c in clients:
            period = client_periods[c]
            cap = client_caps[c]
            time = client_times[c]

            if time <= duration:
                lines.append(f'1`{{id="{c}",cap={cap}}}@{time}')
                client_caps[c] += 1
                client_times[c] += period

    # Sort lines by time (optional, makes file prettier)
    lines.sort(key=lambda x: int(x.split('@')[1]))

    # Write to output file
    with open(output_file, 'w') as f:
        for line in lines:
            f.write(line + '\n')

    print(f"Generated capacity file with {len(lines)} records → {output_file}")

# === Example usage ===

# Define client-specific parameters (you can adjust per client)
client_params = {
    f'c{i}': {'initial_capacity': 0, 'period': 3600}  # default: every hour
    for i in range(1, 21)  # c1 to c20
}

generate_capacity_growth('locations.csv', 'client_capacities.txt', client_params)
