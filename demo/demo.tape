# Records demo/demo.gif. Run from the repo root after demo/setup.sh, with commit-warden on PATH.
Output demo/demo.gif

Set Shell "bash"
Set FontSize 18
Set Width 1100
Set Height 480
Set Padding 24
Set Theme "Catppuccin Mocha"
Set TypingSpeed 45ms

Hide
Type "export WARDEN_HOME=/tmp/warden-demo/home PS1='$ ' && cd /tmp/warden-demo/shop && clear"
Enter
Show

Type "# the agent could not make test_total pass, so it changed the test"
Enter
Sleep 600ms
Type "git diff --cached --stat"
Enter
Sleep 1.5s
Type "git commit -m 'fix failing cart test'"
Enter
Sleep 4s
Type "commit-warden allow   # only a person can say yes, in a dialog"
Sleep 3s
