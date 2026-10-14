import sys
for l in sys.stdin:
    for marker in ("repo\\", "site-packages\\"):
        i = l.find(marker)
        if i >= 0:
            j = l.rfind(" ", 0, i)
            l = l[: j + 1] + l[i + len(marker):]
    print(l.rstrip())
