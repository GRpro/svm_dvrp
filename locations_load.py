import csv
import xml.etree.ElementTree as ET


def parse_kml(file_path):
    ns = {'kml': 'http://www.opengis.net/kml/2.2'}
    tree = ET.parse(file_path)
    root = tree.getroot()

    placemarks = []
    for placemark in root.findall('.//kml:Placemark', ns):
        name = placemark.find('kml:name', ns).text
        coord_text = placemark.find('.//kml:coordinates', ns).text.strip()
        lon, lat, *_ = map(float, coord_text.split(','))
        placemarks.append({'name': name, 'lat': lat, 'lon': lon})
    return placemarks


placemarks = parse_kml('SWM bins.kml')

for p in placemarks:
    print(f"{p['name']},{p['lat']},{p['lon']}")

with open('locations.csv', 'w', newline='') as csvfile:
    writer = csv.writer(csvfile)
    writer.writerow(['name', 'lat', 'lon'])
    for p in placemarks:
        writer.writerow([p['name'], p['lat'], p['lon']])
