# awsk: AWS SSO keys for this shell, with favorites. awsk.py does the work.
# This wrapper sources its output for `export` and `clear`, because only the
# shell can change its own variables. install.sh symlinks this file.
set -g __awsk_py (path resolve (status filename) | path dirname)/../../awsk.py

function awsk --description 'AWS SSO keys for this shell, with favorites'
    switch "$argv[1]"
        case exec profile fav _favs refresh who help -h --help
            command python3 $__awsk_py $argv
        case clear
            command python3 $__awsk_py clear | source
        case '*'
            set -l out (command python3 $__awsk_py export $argv)
            or return
            printf '%s\n' $out | source
    end
end
