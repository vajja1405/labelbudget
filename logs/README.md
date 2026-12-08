# logs/us101.json.gz

Five minutes of recorded freeway traffic: 866 vehicles, ten positions a second.
`python3 -m labelbudget replay` reads it, and the "Recorded traffic" section of the page shows
scenarios cut from it.

## Source and licence

| | |
|---|---|
| Dataset | Next Generation Simulation (NGSIM) Vehicle Trajectories and Supporting Data |
| Publisher | U.S. Department of Transportation, Federal Highway Administration |
| Portal | <https://data.transportation.gov/d/8ect-6jqj> |
| DOI | <https://doi.org/10.21949/1504477> |
| Licence | Creative Commons Attribution-ShareAlike 3.0, <https://creativecommons.org/licenses/by-sa/3.0/> |
| Accessed | 7 December 2026 |

This file is adapted from that dataset. So are the vehicle positions under `"scenarios"` in
`docs/replay-data.js`, which are cut from this file. Both are shared under the same licence,
CC BY-SA 3.0. That licence covers this data only, not the code in this repository.

The same information travels inside the file, under `"source"`. The `replay` command prints the
dataset, the publisher and the licence from it.

## What was recorded

The FHWA fact sheet for this location
([FHWA-HRT-07-030](https://www.fhwa.dot.gov/publications/research/operations/07030/index.cfm)) describes it:

- southbound US 101 (the Hollywood Freeway) in Los Angeles, on 15 June 2005;
- a study area about 640 m (2,100 ft) long, with five main lanes and an auxiliary lane between the
  Ventura Boulevard on-ramp and the Cahuenga Boulevard off-ramp;
- eight synchronized video cameras on a 36-storey building next to the freeway, and vehicle
  positions extracted from the video every tenth of a second;
- three 15-minute periods between 7:50 and 8:35 a.m., as congestion builds.

## What this file holds

The five minutes from 07:54:39.7 to 07:59:39.7 local time. They lie inside the first 15-minute
period. Vehicle ids repeat between NGSIM's periods, so an export must stay inside one.

- 374,461 rows of 873 vehicles were read; 866 vehicles are kept.
- Lane centres, from the left: 2.07, 5.64, 9.10, 12.50, 16.10 and 19.49 m. The first five run
  through; the sixth is the auxiliary lane. Vehicles on the two ramps keep their tracks but
  have no lane here.

## Changes made to the source

The licence asks that changes are stated. `labelbudget/ngsim.py` makes them, in this order:

1. Positions are moved from the centre of each vehicle's front edge to the centre of its box,
   and feet are converted to metres.
2. Positions are smoothed with a symmetric exponential moving average 0.5 s wide. This is the
   treatment and the width used by Thiemann, Treiber and Kesting (Transportation Research
   Record 2088, 2008, pp. 90-101). NGSIM positions are noisy: differencing them as recorded
   gives accelerations over 3 m/s² in 18.0% of samples. After smoothing it is 0.5% (1.3% in the
   file as stored, because of the rounding in step 5).
3. Tracks shorter than one second are dropped (7 of them).
4. Each lane's centre is taken to be the median lateral position of the vehicles NGSIM
   assigned to that lane.
5. Positions, vehicle lengths and widths, and lane centres are rounded to 1 cm when the file is
   written.

Speeds are not stored. The package takes them from the positions by central differences.

## Rebuilding the file

Download the rows from the portal's API, eight pages of 50,000:

```
https://data.transportation.gov/resource/8ect-6jqj.csv
  ?$select=vehicle_id,frame_id,global_time,local_x,local_y,v_length,v_width,v_class,lane_id,preceding
  &$where=location='us-101' AND global_time >= 1118847279700 AND global_time < 1118847579700
  &$order=frame_id,vehicle_id
  &$limit=50000&$offset=0        (then 50000, 100000, ... 350000)
```

Save the pages as `us101_part0.csv` to `us101_part7.csv`, then:

```
python3 -m labelbudget ngsim us101_part*.csv --name us101 --out logs/us101.json.gz \
  --source "dataset=Next Generation Simulation (NGSIM) Vehicle Trajectories and Supporting Data" \
  --source "publisher=U.S. Department of Transportation, Federal Highway Administration" \
  --source "licence=CC BY-SA 3.0" \
  --source "licence_url=https://creativecommons.org/licenses/by-sa/3.0/" \
  --source "location=US 101 southbound, Los Angeles, California" \
  --source "period=15 June 2005, 07:54:39.7 to 07:59:39.7 local time" \
  --source "url=https://data.transportation.gov/d/8ect-6jqj" \
  --source "doi=https://doi.org/10.21949/1504477" \
  --source "accessed=2026-12-07" \
  --source "query=location='us-101' AND global_time >= 1118847279700 AND global_time < 1118847579700"
```

The command writes the same bytes on every run for the same rows: gzip level 9, with no time
stamp and no file name in the header. The committed file's SHA-256 is

```
ed83d82b359bcfbe6b1a1c283915b7ab5fcdb0a95277420a4f11c5675ee2f688
```

A Python built on a different zlib (zlib-ng, for example) packs the same JSON into different
bytes. In that case compare the unpacked file (`gzip -dc logs/us101.json.gz | shasum -a 256`):

```
e8a66d0f5b6b72f9ed09fd2cdb7acb6d4ac201779b8fb2e0327a4e48b7f31ded
```

After rebuilding, refresh the page's copy: `python3 -m labelbudget.replay_site docs/replay-data.js`.
