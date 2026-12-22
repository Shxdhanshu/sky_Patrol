"""Train the photo model ("spotter") that finds people, vehicles and bicycles in thermal drone photos.

    python scripts/train_spotter.py path/to/HIT-UAV/normal_json out_folder [minutes] [weights to continue from]

Data: HIT-UAV (Suo et al., 2023, CC BY 4.0). The dataset's own split puts photos of one flight in both train and test.
This script holds back whole flights instead: the last night flight at 60, 80, 100 and 120 m and the last day flight at 70, 110
and 130 m. Those flights are never trained on, but the same places can appear in training from another height.
(A first try held back the last flight at every height. That left almost no bicycles or daytime cars to learn from.)
Not needed to run the site: the finished model is saved in web/spotter.onnx.
"""
import glob, json, os, random, sys, time
from collections import defaultdict

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

NAMES = ["person", "vehicle", "bicycle"]
CLASS = {"Person": 0, "Car": 1, "OtherVehicle": 1, "Bicycle": 2}      # "DontCare" boxes are ignored when scoring
W, H, STRIDE = 640, 512, 4
HELD_BACK = {(True, 60), (True, 80), (True, 100), (True, 120), (False, 70), (False, 110), (False, 130)}      # (night?, height)


def load(root):
    items = []
    for path in glob.glob(f"{root}/annotations/*.json"):
        d = json.load(open(path))
        cats, boxes = {c["id"]: c["name"] for c in d["categories"]}, defaultdict(list)
        for a in d["annotation"]:
            boxes[a["image_id"]].append((CLASS.get(cats[a["category_id"]], -1), *a["bbox"]))
        for im in d["images"]:
            light, height, angle, _, n = im["filename"][:-4].split("_")
            f = glob.glob(f"{root}/*/{im['filename']}")[0]
            items.append(dict(name=im["filename"][:-4], path=f, night=light == "1", height=int(height), angle=int(angle), n=int(n), boxes=boxes[im["id"]]))
    return sorted(items, key=lambda i: i["n"])


def split(items):
    """One flight = photos in a row with the same light and height."""
    flights = []
    for i in items:
        key = (i["night"], i["height"])
        if not flights or flights[-1][0] != key:
            flights.append((key, []))
        flights[-1][1].append(i)
    by = defaultdict(list)
    for key, photos in flights:
        by[key].append(photos)
    test = [i for key in HELD_BACK for i in by[key][-1]]
    held = {i["name"] for i in test}
    return [i for i in items if i["name"] not in held], test


def block(a, b, stride=1):
    return nn.Sequential(nn.Conv2d(a, b, 3, stride, 1, bias=False), nn.BatchNorm2d(b), nn.ReLU(True))


class Spotter(nn.Module):
    """A small network: for every 4x4 patch it says how likely a thing's centre is there, and how big the thing is."""
    def __init__(self, c=24):
        super().__init__()
        self.stem = nn.Sequential(nn.Conv2d(1, c // 2, 3, 2, 1, bias=False), nn.BatchNorm2d(c // 2), nn.ReLU(True), nn.Conv2d(c // 2, c, 3, 1, 1, bias=False), nn.BatchNorm2d(c), nn.ReLU(True))
        self.d4 = nn.Sequential(block(c, 2 * c, 2), block(2 * c, 2 * c))
        self.d8 = nn.Sequential(block(2 * c, 3 * c, 2), block(3 * c, 3 * c), block(3 * c, 3 * c))
        self.d16 = nn.Sequential(block(3 * c, 5 * c, 2), block(5 * c, 5 * c), block(5 * c, 5 * c), block(5 * c, 3 * c))
        self.u8, self.u4 = block(3 * c, 2 * c), block(2 * c, 2 * c)
        self.heat = nn.Sequential(nn.Conv2d(2 * c, 2 * c, 3, 1, 1), nn.ReLU(True), nn.Conv2d(2 * c, len(NAMES), 1))
        self.size = nn.Sequential(nn.Conv2d(2 * c, 2 * c, 3, 1, 1), nn.ReLU(True), nn.Conv2d(2 * c, 4, 1))
        self.heat[-1].bias.data.fill_(-4.0)

    def forward(self, x):
        x = (x - x.mean((2, 3), keepdim=True)) / (x.std((2, 3), keepdim=True) + 1e-3)
        d4 = self.d4(self.stem(x)); d8 = self.d8(d4); d16 = self.d16(d8)
        u = self.u8(d8 + F.interpolate(d16, scale_factor=2, mode="nearest"))
        u = self.u4(d4 + F.interpolate(u, scale_factor=2, mode="nearest"))
        return torch.sigmoid(self.heat(u)), self.size(u)               # size: log w, log h, centre offset x, y


def sample(item, crop=320):
    im = cv2.imread(item["path"], 0)
    zoom = random.uniform(0.75, 1.35)
    cw = min(int(crop / zoom), H)
    boxes = [b for b in item["boxes"] if b[0] >= 0]
    if boxes and random.random() < 0.7:
        b = random.choice(boxes); cx, cy = b[1] + b[3] / 2, b[2] + b[4] / 2
    else:
        cx, cy = random.uniform(0, W), random.uniform(0, H)
    x0, y0 = int(np.clip(cx - random.uniform(.2, .8) * cw, 0, W - cw)), int(np.clip(cy - random.uniform(.2, .8) * cw, 0, H - cw))
    k = crop / cw
    im = cv2.resize(im[y0:y0 + cw, x0:x0 + cw], (crop, crop), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255
    im = np.clip((im - .5) * random.uniform(.7, 1.3) + .5 + random.uniform(-.12, .12) + np.random.randn(crop, crop).astype(np.float32) * random.uniform(0, .03), 0, 1)
    fx, fy = random.random() < .5, random.random() < .5
    im = im[::-1 if fy else 1, ::-1 if fx else 1].copy()
    g = crop // STRIDE
    heat, size, mask = np.zeros((3, g, g), np.float32), np.zeros((4, g, g), np.float32), np.zeros((g, g), np.float32)
    ys, xs = np.mgrid[:g, :g]
    for c, x, y, w, h in item["boxes"]:
        x, y, w, h = (x - x0) * k, (y - y0) * k, w * k, h * k
        x, y = crop - x - w if fx else x, crop - y - h if fy else y
        cx, cy = (x + w / 2) / STRIDE, (y + h / 2) / STRIDE
        if not (0 <= cx < g and 0 <= cy < g) or c < 0 or w < 2 or h < 2:
            continue
        s = max(.7, .12 * min(w, h) / STRIDE)
        heat[c] = np.maximum(heat[c], np.exp(-((xs - int(cx)) ** 2 + (ys - int(cy)) ** 2) / (2 * s * s)))
        size[:, int(cy), int(cx)] = np.log(w), np.log(h), cx - int(cx), cy - int(cy)
        mask[int(cy), int(cx)] = 1
    return im[None], heat, size, mask


def loss_of(heat, size, th, ts, m):
    p, pos = heat.clamp(1e-4, 1 - 1e-4), th.ge(.999).float()
    n = pos.sum().clamp(min=1)
    a = -(pos * (1 - p) ** 2 * p.log()).sum() - ((1 - pos) * (1 - th) ** 4 * p ** 2 * (1 - p).log()).sum()
    return a / n + ((size - ts).abs() * m[:, None]).sum() / n


def boxes_of(heat, size, floor=.05, most=200):
    """Peaks of the heat map -> [class, score, x, y, w, h]. web/spotter.js does the same thing."""
    top = (F.max_pool2d(heat, 3, 1, 1) == heat) & (heat > floor)
    out = []
    for c, y, x in top[0].nonzero().tolist():
        lw, lh, ox, oy = size[0, :, y, x].tolist(); w, h = np.exp(lw), np.exp(lh)
        out.append([c, float(heat[0, c, y, x]), (x + ox) * STRIDE - w / 2, (y + oy) * STRIDE - h / 2, w, h])
    out.sort(key=lambda b: -b[1]); keep = []
    for b in out[:most]:
        if all(b[0] != k[0] or iou(b[2:], k[2:]) < .5 for k in keep):
            keep.append(b)
    return keep


def iou(a, b):
    w, h = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]), min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return 0 if w <= 0 or h <= 0 else w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


def predict(net, items):
    net.eval()
    with torch.no_grad():
        return {i["name"]: boxes_of(*net(torch.from_numpy(cv2.imread(i["path"], 0)[None, None].astype(np.float32) / 255))) for i in items}


def match(items, pred, cls, need=.5):
    """Every prediction as (score, right?), and the number of real things. One real thing can be matched once."""
    rows, total = [], 0
    for i in items:
        real, skip = [b[1:] for b in i["boxes"] if b[0] == cls], [b[1:] for b in i["boxes"] if b[0] == -1]
        total += len(real); used = set()
        for b in (b for b in pred[i["name"]] if b[0] == cls):
            best = max(((iou(b[2:], r), k) for k, r in enumerate(real) if k not in used), default=(0, None))
            if best[0] >= need:
                used.add(best[1]); rows.append((b[1], 1))
            elif not any(iou(b[2:], s) > .2 for s in skip):
                rows.append((b[1], 0))
    return sorted(rows, reverse=True), total


def ap(rows, total):
    tp = np.cumsum([r[1] for r in rows]); p = tp / np.arange(1, len(rows) + 1); r = tp / max(total, 1)
    p = np.maximum.accumulate(p[::-1])[::-1] if len(p) else p
    return float(np.sum(np.diff(np.r_[0, r]) * p)) if len(p) else 0.0


def at(rows, total, cut):
    k = [r[1] for r in rows if r[0] >= cut]
    return dict(found=round(100 * sum(k) / max(total, 1), 1), right=round(100 * sum(k) / max(len(k), 1), 1), things=total)


def main(root, out, minutes=30, weights=None):
    random.seed(1); np.random.seed(1); torch.manual_seed(1); cv2.setNumThreads(1)
    items = load(root); train, test = split(items)
    tune = train[::12]; train = [i for i in train if i not in tune]     # tune: only used to pick the score cut-off
    print("train", len(train), "tune", len(tune), "test", len(test), flush=True)
    net = Spotter().to(memory_format=torch.channels_last); print("numbers in the model:", sum(p.numel() for p in net.parameters()), flush=True)
    if weights:
        net.load_state_dict(torch.load(weights))
    opt = torch.optim.AdamW(net.parameters(), 2e-3, weight_decay=1e-3); t0, step, avg = time.time(), 0, 0
    pool = torch.utils.data.DataLoader([0] * 10**7, batch_size=12, num_workers=1, collate_fn=lambda b: [torch.from_numpy(np.stack(x)) for x in zip(*(sample(random.choice(train)) for _ in b))], worker_init_fn=lambda k: (random.seed(k + 7), np.random.seed(k + 7)))
    for im, th, ts, m in pool:
        done = (time.time() - t0) / 60 / minutes
        if done >= 1:
            break
        for g in opt.param_groups:
            g["lr"] = 3e-3 * min(1, (step + 1) / 200) * (.5 + .5 * np.cos(np.pi * done)) + 1e-5
        net.train()
        with torch.autocast("cpu", torch.bfloat16):                     # about twice as fast on newer processors
            heat, size = net(im.to(memory_format=torch.channels_last))
        l = loss_of(heat.float(), size.float(), th, ts, m); opt.zero_grad(); l.backward(); nn.utils.clip_grad_norm_(net.parameters(), 5); opt.step()
        step += 1; avg = .98 * avg + .02 * l.item()
        if step % 200 == 0:
            print(step, f"{done:.0%} loss {avg:.2f}", flush=True); torch.save(net.state_dict(), f"{out}/spotter.pt")
    torch.save(net.state_dict(), f"{out}/spotter.pt")
    report(net, train, tune, test, step, out)


def report(net, train, tune, test, step, out):
    pred = predict(net, tune); cuts = []
    for c in range(3):                                                  # cut-off with the best balance of found and right
        rows, total = match(tune, pred, c)
        cuts.append(max((x / 100 for x in range(10, 80, 2)), key=lambda t: (lambda s: 2 * s["found"] * s["right"] / max(s["found"] + s["right"], 1))(at(rows, total, t))))
    pred = predict(net, test)
    res = dict(train_photos=len(train) + len(tune), test_photos=len(test), steps=step, cuts=dict(zip(NAMES, cuts)), all={}, by_height={}, by_light={})
    for c, n in enumerate(NAMES):
        rows, total = match(test, pred, c); res["all"][n] = dict(at(rows, total, cuts[c]), ap50=round(100 * ap(rows, total), 1))
    for key, get in (("by_height", lambda i: i["height"]), ("by_light", lambda i: "night" if i["night"] else "day")):
        for v in sorted({get(i) for i in test}):
            some = [i for i in test if get(i) == v]
            res[key][str(v)] = dict(at(*match(some, pred, 0), cuts[0]), photos=len(some))
    json.dump(res, open(f"{out}/spotter.json", "w"), indent=1); json.dump(pred, open(f"{out}/pred.json", "w")); print(json.dumps(res, indent=1))
    net.eval(); torch.onnx.export(net, torch.zeros(1, 1, H, W), f"{out}/spotter.onnx", input_names=["photo"], output_names=["heat", "size"], opset_version=17, dynamo=False)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 30, *sys.argv[4:5])
