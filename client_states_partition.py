import csv
import os

from route_states_partition import remove_files_by_prefix


def split_client_states(csv_file, output_prefix='client_states_', partition_seconds=7200):
    partitions = {}

    with open(csv_file, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            time_s = int(row['time_s'])
            partition_start = (time_s // partition_seconds) * partition_seconds

            cpn_line = f'1`{{id="{row["id"]}",cap={row["cap"]}}}@{row["time_s"]}'
            partitions.setdefault(partition_start, []).append(cpn_line)

    for partition_start, lines in sorted(partitions.items()):
        filename = os.path.join('simulate', f'{output_prefix}{partition_start}.txt')
        with open(filename, 'w') as f:
            f.write('\n'.join(lines))
        print(f"Written {len(lines)} lines to {filename}")

    with open(os.path.join('simulate', 'client_states_partitions.txt'), 'w') as f:
        for partition_start in sorted(partitions.keys()):
            f.write(f'1`{partition_start}@{partition_start}\n')

    print("All partitions saved and client_states_partitions.txt written.")

if __name__ == '__main__':
    # remove previous data
    remove_files_by_prefix('simulate', 'client_state')
    split_client_states('client_states.csv')
