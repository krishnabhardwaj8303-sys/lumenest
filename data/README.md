# data/

| Folder | Contents | File names |
|---|---|---|
| `simulated/` | data produced by the simulator or mock sensors | `sim_*.csv`, first line `# source=SIMULATED` |
| `real/` | measurements from the real MYOSA hardware and the reference radiometer | `real_*.csv`, first line `# source=REAL` |

`core_python/lumenest/datasets.py` refuses to write or read a file whose folder, name, header and rows disagree,
so simulated numbers cannot end up in a results table by accident. **Never copy files between the two folders.**
