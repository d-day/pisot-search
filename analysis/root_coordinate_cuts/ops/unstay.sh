# unstay.sh (run on the node through q.sh): remove the stay-up marker and report what is still running.
# A held node (PISOT_HOLD=1) does not power off by itself after this: stop it with the project's stop.sh.
cd ~/t14run/t14cuts2 || exit 1
echo "running jobs of mine: $(pgrep -fc 'drive2.py|fallback.py|recheck.py|drive_l2.py|collect|push.py|unit_test')"
sudo rm -f /var/lib/pisot/data/stay_up
# anything else that is busy here?  Another session may share the node (on 2026-12-23 a stop cut off a certcheck run).
echo "busiest processes (stop the node only if none of these is someone's job):"
ps -eo pcpu,etimes,user,args --sort=-pcpu | awk 'NR > 1 && $1 > 20' | head -5 | cut -c1-110
echo "stay_up markers left: $(ls /var/lib/pisot/data/stay_up 2>/dev/null | wc -l); hold: $(sudo grep -c '^PISOT_HOLD=1' /etc/pisot/node.env); budget estimate: $(sudo cat /var/lib/pisot/data/budget_est.json 2>/dev/null | cut -c1-60)"
