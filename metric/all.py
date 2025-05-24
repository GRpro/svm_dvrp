
import client
import client_service
import unload
import route
import route_diagram
import vehicle

if __name__ == '__main__':
    period = 1
    client.compute(period)
    client_service.compute(period)
    unload.compute(period)
    route.compute(period)
    vehicle.compute(period)
    route_diagram.compute(period)

