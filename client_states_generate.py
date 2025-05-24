import csv

def load_clients_from_csv(file_path):
    clients = []
    with open(file_path, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            name = row['name']
            if name.startswith('c'):
                clients.append(name)
    return clients

load = 200 # dm3

def generate_capacity_growth(locations_file, output_file, client_params, duration=7 * 86400):
    clients = load_clients_from_csv(locations_file)

    client_caps = {client: client_params.get(client, {'initial_capacity': 0})['initial_capacity'] for client in clients}
    client_times = {client: 0 for client in clients}
    client_periods = {client: client_params.get(client, {'period': 3600})['period'] for client in clients}

    records = []

    while any(client_times[c] <= duration for c in clients):
        for c in clients:
            period = client_periods[c]
            cap = client_caps[c]
            time = client_times[c]

            if time <= duration:
                records.append({'id': c, 'cap': cap, 'time_s': time})
                client_caps[c] = load
                client_times[c] += period

    records.sort(key=lambda x: x['time_s'])

    with open(output_file, 'w', newline='') as csvfile:
        fieldnames = ['id', 'cap', 'time_s']
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    print(f"Generated {len(records)} client state records → {output_file}")

# Example usage
client_params = {
    f'c{i}': {'initial_capacity': 0, 'period': 7200}
    for i in range(1, 11)
}

generate_capacity_growth('locations.csv', 'client_states.csv', client_params)
