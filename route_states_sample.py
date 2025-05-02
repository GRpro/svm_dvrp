# def generate_sampled_weeks(input_file, output_file, weeks=5, seconds_per_week=604800):
#     # Read original lines
#     with open(input_file, 'r') as f:
#         lines = [line.strip() for line in f if line.strip()]
#
#     all_lines = lines.copy()  # include original lines
#
#     for week in range(1, weeks + 1):
#         shift = week * seconds_per_week
#         for line in lines:
#             if '@' not in line:
#                 continue  # skip malformed lines
#             record, time_part = line.rsplit('@', 1)
#             try:
#                 original_time = int(time_part)
#             except ValueError:
#                 continue  # skip lines with invalid time
#             new_time = original_time + shift
#             new_line = f"{record}@{new_time}"
#             all_lines.append(new_line)
#
#     # Write all lines to the new file
#     with open(output_file, 'w') as f:
#         for line in all_lines:
#             f.write(line + '\n')
#
#     print(f"Generated {len(all_lines)} records (original + {weeks} weeks) to {output_file}")
#
# # Example usage:
# generate_sampled_weeks('route_states.txt', 'route_states_sampled.txt', weeks=5)
