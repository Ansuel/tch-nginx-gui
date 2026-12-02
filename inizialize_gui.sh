#!/bin/bash

declare -a modular_dir=(
	"base"
	"gui_file"
	"traffic_mon"
	"luci_wireless"
	"smartphone"
	"upgrade-pack-specificDGA"
	"upgrade-pack-specificTG800"
	"upgrade-pack-specificTG789"
	"upgrade-pack-specificTG789Xtream35B"
	"telstra_gui"
	"ledfw_support-specificTG788"
	"ledfw_support-specificTG789"
	"ledfw_support-specificTG799"
	"ledfw_support-specificTG800"
	"ledfw_support-specificDGA"
	"ledfw_support-specificDGA4131"
	"ledfw_support-specificDGA4331"
)

if [ "$1" == "dev" ]; then
	echo "Dev build detected"
	type="_dev"
fi

if [ "$CI" == "true" ]; then
	TYPE="$(cat $HOME/gui_build/data/type)"
	if [ $TYPE == "PREVIEW" ]; then
		type="_preview"
	elif [ $TYPE == "DEV" ]; then
		type="_dev"
	elif [ $TYPE != "STABLE" ]; then
		type="_"$TYPE
	fi
fi

mkdir -p compressed

echo "Creating GUI dir"

if [ -d total ]; then
	rm -r total
fi

mkdir total

if [ ! -d total/tmp ]; then
	mkdir total/tmp
	#This is needed as on installation this will overwrite permission of /tmp dir
	chmod 777 total/tmp
fi

for index in "${modular_dir[@]}"; do
	if [[ $index == "gui_file" ]]; then
		(cd decompressed/gui_file && md5sum tmp/status-led-eventing.lua_new > tmp/status-led-eventing.md5sum)
	fi

	case "$index" in
		base|gui_file|traffic_mon)
			rm -f "compressed/$index.tar.bz2"
			cp -dr "decompressed/$index/"* total
			;;
		ledfw_support-specific*)
			rm -f "compressed/$index.tar.bz2"
			(
				cd "decompressed/$index"
				md5sum etc/ledfw/stateMachines.lua > stateMachines.md5sum
				BZIP2=-9 tar --mtime='2018-01-01' -cjf "../../total/tmp/$index.tar.bz2" * --owner=0 --group=0
			)
			;;
		*)
			(
				cd "decompressed/$index"
				BZIP2=-9 tar --mtime='2018-01-01' -cjf "../../compressed/$index.tar.bz2" * --owner=0 --group=0
			)
			case "$index" in
				luci_wireless|upgrade-pack-*) ;;
				*) cp "compressed/$index.tar.bz2" total/tmp ;;
			esac
			;;
	esac
done

(cd total && BZIP2=-9 tar -cjf "../compressed/GUI$type.tar.bz2" * --owner=0 --group=0)
