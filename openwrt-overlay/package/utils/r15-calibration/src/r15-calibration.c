// SPDX-License-Identifier: GPL-2.0-or-later OR MIT
#define _DARWIN_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#include <expat.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

#define XML_LIMIT (4U * 1024 * 1024)
#define NAME_LIMIT 65536
#define ROOT "Config_Information_File_HS"
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

enum field {
	THER, XCAP, KFREE, PA, TSSI, CCK_A, CCK_B, HT40_A, HT40_B,
	DIFF_2S, DIFF_HT20, DIFF_OFDM, TSSI_A, TSSI_B, XTAL, THERM_A, THERM_B,
	FIELD_COUNT
};

static const char *const keys[FIELD_COUNT] = {
	"HW_WLAN1_11N_THER", "HW_WLAN1_11N_XCAP", "HW_WLAN1_11N_KFREE_ENABLE",
	"HW_WLAN1_11N_PA_TYPE", "HW_WLAN1_11N_TSSI_ENABLE",
	"HW_WLAN1_TX_POWER_CCK_A", "HW_WLAN1_TX_POWER_CCK_B",
	"HW_WLAN1_TX_POWER_HT40_1S_A", "HW_WLAN1_TX_POWER_HT40_1S_B",
	"HW_WLAN1_TX_POWER_DIFF_HT40_2S", "HW_WLAN1_TX_POWER_DIFF_HT20",
	"HW_WLAN1_TX_POWER_DIFF_OFDM", "HW_5G_BW40_1S_TSSI_A",
	"HW_5G_BW40_1S_TSSI_B", "HW_XCAP_WLAN0_AX",
	"HW_THERMAL_A_WLAN0", "HW_THERMAL_B_WLAN0",
};

struct input {
	XML_Parser parser;
	char *value[FIELD_COUNT];
	char **names;
	size_t count, capacity;
	int seen_root;
};

static int space(unsigned char c)
{
	return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f';
}

static void XMLCALL element(void *arg, const char *tag, const char **attr)
{
	struct input *in = arg;
	const char *name = NULL, *value = NULL;
	size_t i, len;

	if (!in->seen_root) {
		in->seen_root = 1;
		if (strcmp(tag, ROOT))
			goto bad;
	}
	/* The OEM format is unnamespaced; target libexpat disables EXPAT_NS. */
	for (const char **a = attr; *a; a += 2)
		if (!strcmp(*a, "xmlns") || !strncmp(*a, "xmlns:", 6))
			goto bad;
	if (strcmp(tag, "Value"))
		return;
	for (; *attr; attr += 2) {
		if (!strcmp(attr[0], "Name"))
			name = attr[1];
		else if (!strcmp(attr[0], "Value"))
			value = attr[1];
	}
	if (!name || !*name || !value || in->count >= NAME_LIMIT)
		goto bad;
	len = strlen(name);
	if (space(name[0]) || space(name[len - 1]))
		goto bad;
	if (in->count == in->capacity) {
		size_t next = in->capacity ? in->capacity * 2 : 128;
		char **p = realloc(in->names, next * sizeof(*p));

		if (!p)
			goto bad;
		in->names = p;
		in->capacity = next;
	}
	in->names[in->count] = strdup(name);
	if (!in->names[in->count])
		goto bad;
	in->count++;
	for (i = 0; i < FIELD_COUNT; i++) {
		if (strcmp(name, keys[i]))
			continue;
		if (in->value[i] || strlen(value) > 512)
			goto bad;
		in->value[i] = strdup(value);
		if (!in->value[i])
			goto bad;
		break;
	}
	return;
bad:
	XML_StopParser(in->parser, XML_FALSE);
}

static void XMLCALL doctype(void *arg, const char *name, const char *system_id,
			    const char *public_id, int internal_subset)
{
	struct input *in = arg;

	(void)name;
	(void)system_id;
	(void)public_id;
	(void)internal_subset;
	XML_StopParser(in->parser, XML_FALSE);
}

static int name_cmp(const void *a, const void *b)
{
	return strcmp(*(char *const *)a, *(char *const *)b);
}

static int parse(struct input *in, FILE *file)
{
	char buf[8192];
	size_t size, total = 0, i;

	in->parser = XML_ParserCreate("UTF-8");
	if (!in->parser)
		return -1;
	XML_SetUserData(in->parser, in);
	XML_SetStartElementHandler(in->parser, element);
	XML_SetStartDoctypeDeclHandler(in->parser, doctype);
	do {
		size = fread(buf, 1, sizeof(buf), file);
		total += size;
		if (total > XML_LIMIT || ferror(file) || memchr(buf, 0, size) ||
		    XML_Parse(in->parser, buf, (int)size, feof(file)) != XML_STATUS_OK)
			return -1;
	} while (!feof(file));
	if (!in->seen_root || !in->count)
		return -1;
	qsort(in->names, in->count, sizeof(*in->names), name_cmp);
	for (i = 1; i < in->count; i++)
		if (!strcmp(in->names[i - 1], in->names[i]))
			return -1;
	return 0;
}

static const char *skip_space(const char *p)
{
	while (space(*p))
		p++;
	return p;
}

static int digit(unsigned char c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	return -1;
}

static int scalar(const char *p, int min, int max, int fallback)
{
	int base = 10, d, n = 0;

	if (!p)
		return fallback;
	p = skip_space(p);
	if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
		p += 2;
		base = 16;
	}
	if ((d = digit(*p)) < 0 || d >= base)
		return -1;
	while ((d = digit(*p)) >= 0 && d < base) {
		n = n * base + d;
		if (n > max)
			return -1;
		p++;
	}
	return n < min || *skip_space(p) ? -1 : n;
}

static int csv(const char *p, uint8_t *out, unsigned int max, int require_set)
{
	unsigned int i, n;
	int d, found = 0;

	if (!p)
		return -1;
	for (i = 0; i < 14; i++) {
		p = skip_space(p);
		if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X'))
			p += 2;
		d = digit(*p);
		if (d < 0)
			return -1;
		n = d;
		if ((d = digit(*++p)) >= 0) {
			n = n * 16 + d;
			p++;
		}
		if (n > max)
			return -1;
		found |= n != 255;
		out[i] = n;
		p = skip_space(p);
		if (*p != (i == 13 ? '\0' : ','))
			return -1;
		if (*p)
			p++;
	}
	return require_set && !found ? -1 : 0;
}

static int generate(const struct input *in, uint8_t cal[124], uint8_t efuse[1536])
{
	char *const *v = in->value;
	const int vals[] = {
		scalar(v[THER], 7, 50, -1), scalar(v[XCAP], 1, 62, -1),
		scalar(v[KFREE], 0, 255, 0), scalar(v[PA], 0, 255, 0), scalar(v[TSSI], 0, 255, 0),
		scalar(v[XTAL], 0, 254, -1), scalar(v[THERM_A], 0, 254, -1),
		scalar(v[THERM_B], 0, 254, -1),
	};
	uint32_t crc = UINT32_MAX;
	size_t i;
	int j;

	for (i = 0; i < ARRAY_SIZE(vals); i++)
		if (vals[i] < 0)
			return -1;
	memcpy(cal, "R15C", 4);
	cal[4] = 1; cal[6] = 3; cal[10] = 124;
	for (i = 0; i < 5; i++)
		cal[12 + i] = vals[i];
	cal[17] = 1; cal[18] = 1;
	for (i = 0; i < 7; i++)
		if (csv(v[CCK_A + i], cal + 20 + 14 * i, i < 4 ? 63 : 255, 0))
			return -1;
	for (i = 0; i < 120; i++) {
		crc ^= cal[i];
		for (j = 0; j < 8; j++)
			crc = (crc >> 1) ^ ((crc & 1) ? UINT32_C(0xedb88320) : 0);
	}
	crc ^= UINT32_MAX;
	for (i = 0; i < 4; i++)
		cal[120 + i] = crc >> (8 * i);

	memset(efuse, 255, 1536);
	if (csv(v[TSSI_A], efuse + 0x222, 255, 1) ||
	    csv(v[TSSI_B], efuse + 0x24c, 255, 1))
		return -1;
	efuse[0x2b9] = vals[5];
	efuse[0x2ca] = 50;
	efuse[0x2d0] = vals[6];
	efuse[0x2d1] = vals[7];
	return 0;
}

static int write_new(const char *path, const uint8_t *bytes, size_t size)
{
	int fd = open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
	FILE *out;
	int ok, closed;

	if (fd < 0)
		return -1;
	out = fdopen(fd, "wb");
	if (!out) {
		close(fd);
		unlink(path);
		return -1;
	}
	ok = fwrite(bytes, 1, size, out) == size && fflush(out) == 0 && fsync(fd) == 0;
	closed = fclose(out);
	if (ok && closed == 0)
		return 0;
	unlink(path);
	return -1;
}

int main(int argc, char **argv)
{
	struct input in = { 0 };
	uint8_t cal[124] = { 0 }, efuse[1536];
	FILE *file;
	struct stat st;
	size_t i;
	int fd, ret = 1;

	if (argc != 4) {
		fputs("usage: r15-calibration XML CAL24_OUT EFUSE5_OUT\n", stderr);
		return 2;
	}
	fd = open(argv[1], O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
	if (fd < 0)
		goto out;
	if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size > XML_LIMIT ||
	    !(file = fdopen(fd, "rb"))) {
		close(fd);
		goto out;
	}
	if (!parse(&in, file) && !generate(&in, cal, efuse) &&
	    !write_new(argv[2], cal, sizeof(cal))) {
		if (!write_new(argv[3], efuse, sizeof(efuse)))
			ret = 0;
		else
			unlink(argv[2]);
	}
	fclose(file);
out:
	for (i = 0; i < in.count; i++)
		free(in.names[i]);
	free(in.names);
	for (i = 0; i < FIELD_COUNT; i++)
		free(in.value[i]);
	if (in.parser)
		XML_ParserFree(in.parser);
	if (ret)
		fputs("R15 calibration: input invalid or output unavailable\n", stderr);
	return ret;
}
