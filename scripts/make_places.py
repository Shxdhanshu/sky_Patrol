"""Build the "angles and places" photo grid and the photos from other datasets, and check how the photo model does on deer.

    python scripts/make_places.py path/to/HIT-UAV folder_from_train_spotter extras_folder

extras_folder holds small samples downloaded by hand:
  bam/    images and labels named bambi_* from huggingface.co/datasets/prometheuslucas/ThermalDroneDeer, test split (CC BY 4.0, BAMBI flights, Austria)
  solar/  a few *_R.JPG from huggingface.co/datasets/Manishsahu53/Solar-Panel-Thermal-Drone-UAV-Images (Apache-2.0, India)
  zoo/    a few photos from github.com/OpenDroneMap/odm_data_zoo (CC0)
  ped/    a few photos from huggingface.co/datasets/Mikiee/Person_Detection_and_Re-Identification_from_Low_Altitude_UAV-based_platform (CC BY 4.0)
"""
import glob, json, os, sys

import cv2
import numpy as np
import torch
from PIL import Image

import train_spotter as T

root, out, extra = sys.argv[1:4]
web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
os.makedirs(f"{web}/photos/places", exist_ok=True); os.makedirs(f"{web}/photos/others", exist_ok=True)
lib = json.load(open(f"{web}/photos/library.json"))
cuts = [lib["cuts"][n] for n in T.NAMES]
flights = []
for i in T.load(f"{root}/normal_json"):
    key = (i["night"], i["height"])
    if not flights or flights[-1][0] != key:
        flights.append((key, []))
    flights[-1][1].append(i)

# which flights show which place, sorted out by eye
PLACES = [("Sports court", "night", [1, 2, 3, 7, 8, 12]), ("Sports court", "day", [4, 5, 6, 10, 11]), ("Running track", "night", [0]), ("Car park with trees", "night", [13, 14]),
          ("Junction with bicycles", "night", [16, 17]), ("Main road", "day", [18, 19]), ("Building yard", "night", [22, 20, 21]), ("Quiet street", "day", [23, 24, 25]),
          ("Side road", "night", [31, 32, 34]), ("Full car park", "day", [29]), ("Open car park", "night", [28, 37]), ("Office block", "night", [33]), ("Round building", "day", [35]), ("Path with bicycles", "day", [36])]
places = []
for name, light, ids in PLACES:
    shots = []
    for k in ids:
        (night, height), photos = flights[k]
        assert night == (light == "night")
        for angle in sorted({p["angle"] for p in photos}):
            best = max((p for p in photos if p["angle"] == angle), key=lambda p: (min(sum(b[0] >= 0 for b in p["boxes"]), 12), -abs(p["n"] - photos[0]["n"])))
            cv2.imwrite(f"{web}/photos/places/{best['name']}.jpg", cv2.imread(best["path"], 0), [cv2.IMWRITE_JPEG_QUALITY, 72])
            shots.append([height, angle, best["name"], [[b[0], 1, *b[1:]] for b in best["boxes"] if b[0] >= 0]])
    places.append(dict(name=name, light=light, shots=sorted(shots)))
lib["places"] = places

net = T.Spotter(); net.load_state_dict(torch.load(f"{out}/spotter.pt")); net.eval()


def see(grey):
    with torch.no_grad():
        return [[b[0], round(b[1], 2), *(round(float(v)) for v in b[2:])] for b in T.boxes_of(*net(torch.from_numpy(grey[None, None].astype(np.float32) / 255))) if b[1] >= cuts[b[0]]]


# deer: the model was never taught animals, so what does it call them?
deer, fooled, photos, wrong, picks = 0, 0, 0, 0, []
for f in sorted(glob.glob(f"{extra}/bam/bambi_*.jpg")):
    im = cv2.imread(f, 0); h, w = im.shape
    c = [int(w * .06), int(h * .09), int(w * .94), int(h * .91)]                                    # cut off the black lens border
    k = min(640 / (c[2] - c[0]), 512 / (c[3] - c[1])); part = cv2.resize(im[c[1]:c[3], c[0]:c[2]], None, fx=k, fy=k)
    grey = np.full((512, 640), 119, np.uint8); y0, x0 = (512 - part.shape[0]) // 2, (640 - part.shape[1]) // 2
    grey[y0:y0 + part.shape[0], x0:x0 + part.shape[1]] = part
    real = []
    for line in open(f[:-3] + "txt"):
        _, cx, cy, bw, bh = map(float, line.split()[:5])
        real.append([((cx - bw / 2) * w - c[0]) * k + x0, ((cy - bh / 2) * h - c[1]) * k + y0, bw * w * k, bh * h * k])
    real = [r for r in real if 0 < r[0] + r[2] / 2 - x0 < part.shape[1] and 0 < r[1] + r[3] / 2 - y0 < part.shape[0]]
    seen = [b for b in see(grey) if b[0] == 0]
    free, hit = list(seen), 0
    for r in real:                                                                                  # each box can count for one deer only
        b = max(free, key=lambda b: T.iou(r, b[2:]), default=None)
        if b and T.iou(r, b[2:]) > .2:
            free.remove(b); hit += 1
    photos += 1; deer += len(real); fooled += hit; wrong += bool(seen)
    picks.append((hit, len(real), f, part, [[0, b[1], b[2] - x0, b[3] - y0, *b[4:]] for b in seen], [[r[0] - x0, r[1] - y0, *r[2:]] for r in real]))
animals = dict(photos=photos, deer=deer, called_person=fooled, pct=round(100 * fooled / deer, 1), photos_with_a_false_person=wrong)
print(animals)

others = []


def add(name, im, title, text, source, url, licence, boxes=(), real=()):
    h, w = im.shape[:2]
    cv2.imwrite(f"{web}/photos/others/{name}.jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 80])
    others.append(dict(file=f"others/{name}.jpg", w=w, h=h, title=title, text=text, source=source, url=url, licence=licence, boxes=list(boxes), real=[[round(v) for v in r] for r in real]))


best = sorted((p for p in picks if p[0] and p[1] <= 6), key=lambda p: (-p[0], p[1])); used = set()
for hit, n, f, part, seen, real in best + sorted((p for p in picks if not p[0] and p[1]), key=lambda p: p[1]):
    flight = os.path.basename(f).split("-")[0]
    if flight in used or len(used) >= 3:
        continue
    used.add(flight)
    add(f"deer_{len(used)}", part, "Deer in a forest, Austria", f"Thermal, at dusk or night. Our model called {hit} of {n} deer a person." if hit else f"Thermal. Our model left {'this deer' if n == 1 else f'these {n} deer'} alone.",
        "BAMBI flights, in Thermal Drone Deer", "https://huggingface.co/datasets/prometheuslucas/ThermalDroneDeer", "CC BY 4.0", seen, real)


def gps(path):
    g = Image.open(path).getexif().get_ifd(34853); d = lambda v: float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
    return f"{d(g[2]):.4f} {g[1]}, {d(g[4]):.4f} {g[3]}"


solar = sorted(glob.glob(f"{extra}/solar/*"))
for n, f in enumerate([solar[1], solar[4]]):
    add(f"solar_{n + 1}", cv2.imread(f), "Solar plant, India", f"Thermal in colour. The brightest panel is the hottest. GPS stored in the photo: {gps(f)}.", "Solar Panel Thermal Drone UAV Images, Manish Sahu",
        "https://huggingface.co/datasets/Manishsahu53/Solar-Panel-Thermal-Drone-UAV-Images", "Apache-2.0")
zoo = sorted(glob.glob(f"{extra}/zoo/*"))
for n, f in enumerate([zoo[2], zoo[3]]):
    im = cv2.imread(f); add(f"zoo_{n + 1}", cv2.resize(im, (900, round(900 * im.shape[0] / im.shape[1])), interpolation=cv2.INTER_AREA), "Zoo from above, Ohio", f"Daylight, straight down. GPS stored in the photo: {gps(f)}.",
        "OpenDroneMap zoo survey", "https://github.com/OpenDroneMap/odm_data_zoo", "CC0")
for n, f in enumerate(sorted(glob.glob(f"{extra}/ped/*pSZwINN1bYCt*") + glob.glob(f"{extra}/ped/*yHqplxEih41j*"))):
    im = cv2.imread(f); add(f"low_{n + 1}", cv2.resize(im, (900, round(900 * im.shape[0] / im.shape[1])), interpolation=cv2.INTER_AREA), "Yard beside a building", "Daylight, only a few metres up, looking across instead of down.",
        "Person Detection from a Low Altitude UAV", "https://huggingface.co/datasets/Mikiee/Person_Detection_and_Re-Identification_from_Low_Altitude_UAV-based_platform", "CC BY 4.0")
lib["others"] = others
json.dump(lib, open(f"{web}/photos/library.json", "w"), separators=(",", ":"))

# people found at each camera angle, on the held-back flights
score = json.load(open(f"{web}/spotter.json")); pred = json.load(open(f"{out}/pred.json")); _, test = T.split(T.load(f"{root}/normal_json"))
score["by_angle"] = {str(a): dict(T.at(*T.match([i for i in test if i["angle"] == a], pred, 0), score["cuts"]["person"]), photos=sum(i["angle"] == a for i in test)) for a in range(30, 100, 10)}
score["animals"] = animals
json.dump(score, open(f"{web}/spotter.json", "w"), indent=1); print(score["by_angle"])
open(f"{web}/photos/SOURCE.txt", "w").write("Photos in this folder, clip_* and court_* : HIT-UAV. Suo, J. et al. Scientific Data 10, 227 (2023). https://doi.org/10.1038/s41597-023-02066-6  CC BY 4.0 https://creativecommons.org/licenses/by/4.0/\n"
    "places/ : HIT-UAV, as above.\n" + "".join(sorted({f"others/{o['file'].split('/')[1].split('_')[0]}_* : {o['source']}. {o['url']}  {o['licence']}\n" for o in others})) +
    "Changes: photos made smaller and re-saved, dark lens borders cut off, videos cut and re-encoded, boxes drawn on top.\n")
print(sum(len(p["shots"]) for p in places), "place photos,", len(places), "places")
