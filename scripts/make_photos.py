"""Pick the real photos and videos shown on the site, and save what the photo model sees in them.

    python scripts/make_photos.py path/to/HIT-UAV folder_from_train_spotter

Photos for the patrol are stand-ins picked to fit a look (person, vehicle, or empty). Their boxes are the dataset's own human
labels, not the model's. The sample photos and three of the four videos come from flights the model never trained on.
"""
import json, os, shutil, subprocess, sys

import cv2
import numpy as np
import torch

import train_spotter as T

root, out = sys.argv[1], sys.argv[2]
web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
os.makedirs(f"{web}/photos", exist_ok=True)
info = json.load(open(f"{out}/spotter.json"))
cuts = [info["cuts"][n] for n in T.NAMES]
items = T.load(f"{root}/normal_json"); _, test = T.split(items)
keep = lambda boxes: [[b[0], *(round(float(v), 2 if k == 0 else 1) for k, v in enumerate(b[1:]))] for b in boxes if b[1] >= cuts[b[0]]]


def save(item, name):
    cv2.imwrite(f"{web}/photos/{name}.jpg", cv2.imread(item["path"], 0), [cv2.IMWRITE_JPEG_QUALITY, 82])
    return f"{name}.jpg"


photos = []
for night in (True, False):
    for far in (True, False):
        for kind in ("person", "vehicle", "empty"):
            low = 80 if kind != "empty" else 110                        # the lowest flights have almost no empty photos
            pool = [i for i in items if i["night"] == night and (i["height"] >= 100 if far else i["height"] <= low)]
            fits = []
            for i in pool:
                n = [sum(b[0] == c for b in i["boxes"]) for c in range(3)]
                main = [b for b in i["boxes"] if b[0] == (0 if kind == "person" else 1)]
                ok = {"person": 1 <= n[0] <= 3 and n[1] <= 3, "vehicle": 1 <= n[1] <= 3 and not n[0], "empty": not n[0] and not n[1]}[kind] and n[2] <= 2
                if ok and all(70 < b[1] + b[3] / 2 < 560 and 90 < b[2] + b[4] / 2 < 420 for b in main):      # visible after the camera view crops the edges
                    fits.append(i)
            step = max(1, len(fits) // 5)
            for i in fits[step // 2::step][:5]:
                photos.append(dict(file=save(i, i["name"]), night=night, far=far, kind=kind, height=i["height"], boxes=[[b[0], 1, *map(float, b[1:])] for b in i["boxes"] if b[0] in (0, 1)]))
            print("night" if night else "day", "far" if far else "near", kind, len(fits))

samples = []       # for the "your own photo" box: one low, one high, one by day
for night, lo, hi in ((True, 80, 80), (True, 120, 120), (False, 70, 70)):
    pool = [i for i in test if i["night"] == night and lo <= i["height"] <= hi and any(b[0] == 0 for b in i["boxes"]) and any(b[0] == 1 for b in i["boxes"])]
    i = pool[len(pool) // 2]; samples.append(dict(file=save(i, "sample_" + i["name"]), height=i["height"]))

ladder = []       # the same sports court at night, from the dataset's own flights. Boxes are the human labels.
for height, lo, hi in ((80, 1230, 1261), (100, 2401, 2440), (110, 2642, 2677), (120, 2898, 2931), (130, 3932, 3952)):
    i = max((i for i in items if lo <= i["n"] <= hi), key=lambda i: sum(b[0] == 0 for b in i["boxes"]))
    ladder.append(dict(file=save(i, f"court_{height}"), height=height, boxes=[[b[0], 1, *map(float, b[1:])] for b in i["boxes"] if b[0] == 0]))

net = T.Spotter(); net.load_state_dict(torch.load(f"{out}/spotter.pt")); net.eval()
clips = []
for src, title, note, start, secs in (
        ("120m-30_3", "Campus road, 120 m", "Night flight. People and cars are only a few pixels wide.", 0, 28),
        ("60m-40_3", "Car park, 60 m", "Night flight, low. Cars are clear, and so are the lamp posts that can fool a model.", 0, 28),
        ("130m-60_3", "Car park, 130 m", "Night flight from the greatest height in the dataset. The model trained on photos from this flight, so it looks better here than it should.", 0, 28),
        ("60m-30_1", "Running track, 60 m", "Night flight. The model trained on photos from this flight, so it looks better here than it should.", 4, 30)):
    name = "clip_" + src.replace("-", "_")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", str(secs), "-i", f"{root}/video_sample/{src}.mov", "-an", "-c:v", "libx264", "-crf", "30", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", f"{web}/photos/{name}.mp4"], check=True)
    v, frames = cv2.VideoCapture(f"{web}/photos/{name}.mp4"), []
    while True:
        ok, im = v.read()
        if not ok:
            break
        with torch.no_grad():
            frames.append([[b[0], round(b[1], 2), *(round(float(x)) for x in b[2:])] for b in keep(T.boxes_of(*net(torch.from_numpy(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)[None, None].astype(np.float32) / 255))))])
    clips.append(dict(file=f"{name}.mp4", title=title, note=note, fps=v.get(cv2.CAP_PROP_FPS), frames=frames)); print(name, len(frames))
json.dump(dict(cuts=info["cuts"], photos=photos, samples=samples, ladder=ladder, clips=clips), open(f"{web}/photos/library.json", "w"), separators=(",", ":"))
shutil.copy(f"{out}/spotter.onnx", f"{web}/spotter.onnx"); shutil.copy(f"{out}/spotter.json", f"{web}/spotter.json")
open(f"{web}/photos/SOURCE.txt", "w").write("Photos and videos: HIT-UAV dataset. Suo, J. et al. Scientific Data 10, 227 (2023). https://doi.org/10.1038/s41597-023-02066-6\nLicence: CC BY 4.0. https://creativecommons.org/licenses/by/4.0/\nChanges: photos re-saved as smaller JPEG, videos cut and re-encoded, boxes drawn on top.\n")
