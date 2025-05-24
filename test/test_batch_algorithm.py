
from server import create_vrp_batch_routes, result_batch_routes_file_name

if __name__ == '__main__':
    file_name = result_batch_routes_file_name(1)
    create_vrp_batch_routes(file_name,
                                     1,
                                     20000,
                                     4000,
                                     5000,
                                     0,
                                     0,
                                     604800
                                     )