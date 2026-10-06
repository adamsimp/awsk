complete -c awsk -f
complete -c awsk -n __fish_use_subcommand -a 'exec profile fav refresh who clear help'
complete -c awsk -n '__fish_use_subcommand; or __fish_seen_subcommand_from exec profile' -a '(awsk _favs)'
complete -c awsk -n '__fish_seen_subcommand_from fav; and test (count (commandline -opc)) -eq 2' -a 'add rm'
complete -c awsk -n '__fish_seen_subcommand_from rm' -a '(awsk _favs)'
complete -c awsk -n '__fish_seen_subcommand_from profile' -l name -r -d 'Profile name'
complete -c awsk -n '__fish_seen_subcommand_from refresh' -l session -r -d 'sso-session name'
