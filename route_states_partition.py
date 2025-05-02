import csv
import os
import glob

def split_csv_to_cpn_partitions(csv_file, output_prefix='route_states_', partition_seconds=10800):
    partitions = {}

    # Read CSV rows
    with open(csv_file, newline='') as csvfile:
        reader = csv.DictReader(csvfile)
        for row in reader:
            time_s = int(row['time_s'])
            partition_start = (time_s // partition_seconds) * partition_seconds

            cpn_line = f'1`{{from="{row["from"]}",to="{row["to"]}",e_dist={row["distance_m"]},e_time={row["duration_traffic_s"]}}}@{row["time_s"]}'
            partitions.setdefault(partition_start, []).append(cpn_line)

    # Write to partitioned files
    for partition_start, lines in sorted(partitions.items()):
        filename = os.path.join('simulate', f'{output_prefix}{partition_start}.txt')
        with open(filename, 'w') as f:
            f.write('\n'.join(lines))
        print(f"Written {len(lines)} lines to {filename}")

    # Write partition summary file
    with open(os.path.join('simulate', 'route_states_partitions.txt'), 'w') as f:
        for partition_start in sorted(partitions.keys()):
            f.write(f'1`{partition_start}@{partition_start}\n')

    print("All partitions saved and route_states_partitions.txt written.")

def remove_files_by_prefix(directory, prefix):
    pattern = os.path.join(directory, f"{prefix}*")
    files = glob.glob(pattern)
    for file_path in files:
        try:
            os.remove(file_path)
            print(f"Removed {file_path}")
        except Exception as e:
            print(f"Failed to remove {file_path}: {e}")

if __name__ == '__main__':
    # remove previous data
    remove_files_by_prefix('simulate', 'route_state')

    split_csv_to_cpn_partitions('route_states.csv')
