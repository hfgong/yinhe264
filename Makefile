CFLAGS ?= -O2 -Wall -Wextra
build/yh264dec: src/yh264dec.c src/tables.h
	mkdir -p build
	$(CC) $(CFLAGS) -o $@ src/yh264dec.c -lm
src/tables.h: tools/gen_tables.py research/yh.py
	python3 -I tools/gen_tables.py
clean:
	rm -rf build
