#!/bin/bash
set -eo pipefail

TYPE="$(cat type)"
if [ "$TYPE" != "STABLE" ] && [ "$TYPE" != "PREVIEW" ]; then
	exit 0
fi

pretranslated_string="--pretranslated: do not change this file"
MAX_JOBS=$(nproc 2>/dev/null || echo 4)

minify_lua() {
	local target="$1"
	local compressed=0
	local append_pretraslate=0

	if grep -q "$target" -e "$pretranslated_string"; then
		append_pretraslate=1
	fi
	echo "Minying $target | Pretranslated: $append_pretraslate"
	
	if ! luasrcdiet --maximum --quiet "$target" -o "$target".min; then 
		echo "Minify error for $target"
		return 1
	fi

	if [ "$append_pretraslate" = 1 ]; then
		sed -i '1s/^/'"$pretranslated_string"'\n/' "$target".min
	fi
	# Remove any comments in the form "code // comment" or "^//" (line start + comment all line)
	perl -i -pe 's/(^[\s\t]*|[\s\t]+)\/\/.*\n//g' "$target".min
	# Remove any new line escaped and reduce html code to one line
	perl -i -pe 's/\\\n[\s\t]*//g' "$target".min
	chmod "$(stat -c "%a" "$target")" "$target".min
	compressed=$(($(stat --printf="%s" "$target")-$(stat --printf="%s" "$target".min)))
	echo "File $target minified for $compressed byte"

	if [ -f "$target".min ]; then
		echo "Moving $(basename "$target".min) to $(basename "$target")"
		rm "$target"
		mv "$target".min "$target"
	fi
}

parse_files() {
	while IFS= read -r -d '' file; do
		while [ "$(jobs -rp | wc -l)" -ge "$MAX_JOBS" ]; do
			wait -n || exit 1
		done
		minify_lua "$file" &
	done < <(find "$1"_files -name "*.$1" -type f -print0)
}

parse_files lua
parse_files lp
parse_files map

wait