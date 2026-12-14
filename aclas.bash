# bash completion for aclas

_aclas() {
    local cur prev cmds cmd i
    COMPREPLY=()
    cur="${COMP_WORDS[COMP_CWORD]}"
    prev="${COMP_WORDS[COMP_CWORD-1]}"
    cmds="status list discover media cutter feed print raw"

    cmd=
    for ((i = 1; i < COMP_CWORD; i++)); do
        case " ${cmds} " in
            *" ${COMP_WORDS[i]} "*) cmd="${COMP_WORDS[i]}"; break ;;
        esac
    done

    case "${prev}" in
        --model|-m) COMPREPLY=( $(compgen -W "lpbccfn" -- "${cur}") ); return 0 ;;
        --via) COMPREPLY=( $(compgen -W "auto usblp cups net socket" -- "${cur}") ); return 0 ;;
        --scale) COMPREPLY=( $(compgen -W "none fit fit-width fit-height" -- "${cur}") ); return 0 ;;
        --fit) COMPREPLY=( $(compgen -W "fill cover contain none" -- "${cur}") ); return 0 ;;
        --fit-count) COMPREPLY=( $(compgen -W "min normal 1 2 3 4" -- "${cur}") ); return 0 ;;
        --post) COMPREPLY=( $(compgen -W "cut none keep" -- "${cur}") ); return 0 ;;
        --dither) COMPREPLY=( $(compgen -W "none threshold floyd ordered bluenoise atkinson jarvis stucki ostromoukhov zhoufang structure" -- "${cur}") ); return 0 ;;
        --image-type) COMPREPLY=( $(compgen -W "portrait animal food landscape product scan anime" -- "${cur}") ); return 0 ;;
        --channel) COMPREPLY=( $(compgen -W "r g b c m y k h s v" -- "${cur}") ); return 0 ;;
        -d|--device) COMPREPLY=( $(compgen -f -- "${cur:-/dev/usb/lp}") ); return 0 ;;
        -f|--file) COMPREPLY=( $(compgen -f -- "${cur}") ); return 0 ;;
    esac

    case "${cmd}" in
        status) COMPREPLY=( $(compgen -W "-q --quiet" -- "${cur}") ); return 0 ;;
        list) COMPREPLY=( $(compgen -W "-j --json -l --jsonl --ndjson -0 --net --lan --probe --subnet" -- "${cur}") ); return 0 ;;
        discover) COMPREPLY=( $(compgen -W "--port --subnet --open-only --json" -- "${cur}") ); return 0 ;;
        media) COMPREPLY=( $(compgen -W "info geom width" -- "${cur}") ); return 0 ;;
        cutter) COMPREPLY=( $(compgen -W "full partial feed feed_partial cut on --feed --via" -- "${cur}") ); return 0 ;;
        feed) COMPREPLY=( $(compgen -W "--mm --dots --lines --via" -- "${cur}") ); return 0 ;;
        print)
            if [[ ${cur} == -* ]]; then
                COMPREPLY=( $(compgen -W "--test --preview -o --output --qr --wifi-qr --ssid --password --title --line --text --large --width --height -n --copies --post -l --landscape -p --portrait --scale --fit --fit-count --min-fill --min-font-size --font-family --font-sans --font-serif --font-mono --font-size --line-height --scale-up --image-type --dither --threshold --brightness --contrast --exposure --channel --margin --via" -- "${cur}") )
            else
                COMPREPLY=( $(compgen -f -- "${cur}") )
            fi
            return 0
            ;;
        raw) COMPREPLY=( $(compgen -W "-f --file -c --command --via" -- "${cur}") ); return 0 ;;
    esac
    if [[ ${cur} == -* ]]; then
        COMPREPLY=( $(compgen -W "--model -m --device -d --host -H --port -p --uri --cups --vid --pid --json --docker --docker-auto --help --version -v -h" -- "${cur}") )
        return 0
    fi
    COMPREPLY=( $(compgen -W "${cmds}" -- "${cur}") )
}
complete -o filenames -F _aclas aclas
