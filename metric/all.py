
import client
import service
import unload
import route
import route_diagram

if __name__ == '__main__':
    period = 1
    client.compute(period)
    service.compute(period)
    unload.compute(period)
    route.compute(period)
    route_diagram.compute(period)
