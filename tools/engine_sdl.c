/* Enemy Infestation portable engine front-end (slices 161-164).
 * SDL3: opens a window sized grid*scale, draws a background plus
 * one filled rect per entity marker, presents, reads pixels back
 * and writes a binary PPM to argv[1] (default "engine_frame.ppm").
 * Works headless with SDL_VIDEODRIVER=dummy. Exit 0 + "frame ok"
 * line on success; exit 1 on any init/parse/render/io failure.
 *
 * Optional argv[2] is a spec file (engine.sdl_spec output):
 *   line 1: "grid_w grid_h scale bg_r bg_g bg_b"
 *   then:   "grid_x grid_y r g b" per marker, drawn in file
 *           order (later markers overwrite earlier ones).
 *   A line "sprite <dump> <px> <py>" (slice 167) loads a raw
 *   RGBA dump ("W H\n" + W*H*4 bytes, engine.sprite_dump_bytes)
 *   and draws it as a texture at window pixel (px,py) AFTER
 *   all markers (sprites on top, file order among sprites).
 *   Dump paths must not contain whitespace.
 *   A "floor <dump> <px> <py>" line (slice 171) loads a dump
 *   the same way but draws it FIRST, under markers/sprites
 *   (level floor image, normally at 0 0).
 * Without a spec, the slice-161 synthetic scene is used
 * (172x184 @4x, warrior (1,1) red, colonist (4,2) cyan).
 *
 * Optional argv[3] is a frame count (default 1, 1..3600). With
 * a spec, the file is RE-READ every frame (a FIFO works as a
 * live feed); window dims must not change mid-loop (exit 1).
 * Each frame pumps SDL events (QUIT ends the loop early,
 * still success), presents, prints "frame i/N presented WxH"
 * (flushed) and delays 16ms between frames. The PPM always
 * holds the last presented frame.
 *
 * Optional argv[4] == "events" (slice 165): after renderer
 * creation, push a synthetic left mouse press at window
 * (26,14) and a RETURN key press through the real SDL event
 * queue. The pump reports "event mouse X Y BUTTON" and
 * "event key KEYSYM" lines (flushed) whenever those events
 * are dequeued, in any mode.
 */
#include <SDL3/SDL.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DEF_GRID_W 172
#define DEF_GRID_H 184
#define DEF_SCALE 4

typedef struct {
    int x, y;
    unsigned char r, g, b;
} Marker;

typedef struct {
    int x, y;              /* window-pixel destination */
    int w, h;
    unsigned char *rgba;   /* owned dump pixels, w*h*4 */
    SDL_Texture *tex;      /* created once a renderer exists */
} Sprite;

static void free_sprites(Sprite *arr, size_t n)
{
    size_t i;
    if (!arr) return;
    for (i = 0; i < n; i++) {
        if (arr[i].tex) SDL_DestroyTexture(arr[i].tex);
        free(arr[i].rgba);
    }
    free(arr);
}

static int make_textures(SDL_Renderer *ren, Sprite *arr, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++) {
        /* Dump bytes are R,G,B,A in memory; on little-endian hosts
         * SDL_PIXELFORMAT_ABGR8888 is exactly that layout (RGBA8888
         * would be A,B,G,R in memory). SDL converts internally
         * when the texture is created from the surface. */
        SDL_Surface *s = SDL_CreateSurfaceFrom(arr[i].w, arr[i].h,
                             SDL_PIXELFORMAT_ABGR8888, arr[i].rgba,
                             arr[i].w * 4);
        if (!s) {
            fprintf(stderr, "CreateSurfaceFrom: %s\n", SDL_GetError());
            return -1;
        }
        arr[i].tex = SDL_CreateTextureFromSurface(ren, s);
        SDL_DestroySurface(s);
        if (!arr[i].tex) {
            fprintf(stderr, "CreateTextureFromSurface: %s\n",
                    SDL_GetError());
            return -1;
        }
    }
    return 0;
}

static int marker(SDL_Renderer *r, int gx, int gy, int scale,
                  unsigned char cr, unsigned char cg, unsigned char cb)
{
    SDL_FRect rect = {(float)(gx * scale), (float)(gy * scale),
                      (float)scale, (float)scale};
    if (!SDL_SetRenderDrawColor(r, cr, cg, cb, 255)) return -1;
    return SDL_RenderFillRect(r, &rect) ? 0 : -1;
}

static unsigned char *g_sound = NULL;
static size_t g_sound_len = 0;

/* Parse spec file into dims + marker array + sprite array.
 * Returns 0 on success; on failure any partial arrays are freed
 * and *out/*sout are left untouched (callers NULL them first). */
static int read_spec(const char *path, int *gw, int *gh, int *scale,
                     unsigned char bg[3], Marker **out, size_t *n_out,
                     Sprite **sout, size_t *ns_out,
                     Sprite **fout, size_t *nf_out)
{
    FILE *f = fopen(path, "r");
    if (!f) { perror("fopen spec"); return -1; }
    int br = 0, bgc = 0, bb = 0;
    if (fscanf(f, "%d %d %d %d %d %d", gw, gh, scale, &br, &bgc, &bb) != 6 ||
        *gw <= 0 || *gh <= 0 || *scale <= 0 ||
        br < 0 || br > 255 || bgc < 0 || bgc > 255 || bb < 0 || bb > 255) {
        fprintf(stderr, "bad spec header\n");
        fclose(f);
        return -1;
    }
    bg[0] = (unsigned char)br; bg[1] = (unsigned char)bgc; bg[2] = (unsigned char)bb;
    Marker *arr = NULL;
    size_t n = 0, cap = 0;
    Sprite *sarr = NULL;
    size_t sn = 0, scap = 0;
    Sprite *farr = NULL;
    size_t fn = 0, fcap = 0;
    char line[1024];
    /* consume the rest of the header line */
    if (!fgets(line, sizeof(line), f)) {
        fclose(f);
        *out = NULL; *n_out = 0; *sout = NULL; *ns_out = 0;
        *fout = NULL; *nf_out = 0;
        return 0;
    }
    while (fgets(line, sizeof(line), f)) {
        if (line[strspn(line, " \t\r\n")] == '\0') continue;  /* blank */
        if (strncmp(line, "sound ", 6) == 0) {
            char spath[512];
            if (sscanf(line + 6, "%511s", spath) != 1) goto bad;
            FILE *sf = fopen(spath, "rb");
            if (!sf) { perror("fopen sound"); goto bad; }
            if (fseek(sf, 0, SEEK_END) != 0) { fclose(sf); goto bad; }
            long slen = ftell(sf);
            if (slen < 0 || fseek(sf, 0, SEEK_SET) != 0) { fclose(sf); goto bad; }
            unsigned char *sbuf = malloc((size_t)slen + 1);
            if (!sbuf) { fclose(sf); goto bad; }
            if (slen > 0 && fread(sbuf, 1, (size_t)slen, sf) != (size_t)slen) { free(sbuf); fclose(sf); goto bad; }
            fclose(sf);
            free(g_sound); g_sound = sbuf; g_sound_len = (size_t)slen;
            continue;
        }
        int is_floor = strncmp(line, "floor ", 6) == 0;
        if (is_floor || strncmp(line, "sprite ", 7) == 0) {
            char spath[512];
            int sx, sy;
            if (sscanf(line + (is_floor ? 6 : 7), "%511s %d %d",
                       spath, &sx, &sy) != 3) {
                fprintf(stderr, "bad sprite directive\n");
                goto bad;
            }
            FILE *sf = fopen(spath, "rb");
            if (!sf) { perror("fopen sprite dump"); goto bad; }
            int sw = 0, sh = 0;
            char hline[64];
            /* read the header as a whole line so fread starts
             * exactly at the pixel bytes (fscanf would leave
             * the stream sitting on the newline) */
            if (!fgets(hline, sizeof(hline), sf) ||
                sscanf(hline, "%d %d", &sw, &sh) != 2 ||
                sw <= 0 || sh <= 0) {
                fprintf(stderr, "bad sprite dump header\n");
                fclose(sf);
                goto bad;
            }
            unsigned char *buf = malloc((size_t)sw * sh * 4);
            if (!buf) { perror("malloc sprite"); fclose(sf); goto bad; }
            if (fread(buf, 1, (size_t)sw * sh * 4, sf) != (size_t)sw * sh * 4) {
                fprintf(stderr, "short sprite dump\n");
                free(buf);
                fclose(sf);
                goto bad;
            }
            fclose(sf);
            {
                Sprite **arrp = is_floor ? &farr : &sarr;
                size_t *np = is_floor ? &fn : &sn;
                size_t *capp = is_floor ? &fcap : &scap;
                if (*np == *capp) {
                    *capp = *capp ? *capp * 2 : 8;
                    Sprite *tmp = realloc(*arrp, *capp * sizeof(**arrp));
                    if (!tmp) { perror("realloc"); free(buf); goto bad; }
                    *arrp = tmp;
                }
                (*arrp)[*np].x = sx; (*arrp)[*np].y = sy;
                (*arrp)[*np].w = sw; (*arrp)[*np].h = sh;
                (*arrp)[*np].rgba = buf; (*arrp)[*np].tex = NULL;
                (*np)++;
            }
        } else {
            int x, y, r, g, b;
            if (sscanf(line, "%d %d %d %d %d", &x, &y, &r, &g, &b) != 5) {
                fprintf(stderr, "bad spec line: %s", line);
                goto bad;
            }
            if (r < 0 || r > 255 || g < 0 || g > 255 || b < 0 || b > 255) {
                fprintf(stderr, "bad spec marker colour\n");
                goto bad;
            }
            if (n == cap) {
                cap = cap ? cap * 2 : 64;
                Marker *tmp = realloc(arr, cap * sizeof(*arr));
                if (!tmp) { perror("realloc"); goto bad; }
                arr = tmp;
            }
            arr[n].x = x; arr[n].y = y;
            arr[n].r = (unsigned char)r; arr[n].g = (unsigned char)g;
            arr[n].b = (unsigned char)b;
            n++;
        }
    }
    fclose(f);
    *out = arr;
    *n_out = n;
    *sout = sarr;
    *ns_out = sn;
    *fout = farr;
    *nf_out = fn;
    return 0;
bad:
    free(arr);
    free_sprites(sarr, sn);
    free_sprites(farr, fn);
    fclose(f);
    return -1;
}

int main(int argc, char **argv)
{
    const char *out = (argc > 1) ? argv[1] : "engine_frame.ppm";
    const char *spec = (argc > 2) ? argv[2] : NULL;
    long frames = 1;
    if (argc > 3) {
        char *end = NULL;
        frames = strtol(argv[3], &end, 10);
        if (!end || *end != '\0' || end == argv[3] ||
            frames < 0 || frames > 3600) {
            fprintf(stderr, "bad frame count: %s\n", argv[3]);
            return 1;
        }
        if (frames == 0) frames = 0x3fffffff;  /* 0 = unbounded until quit */
    }
    int selftest_events = 0;
    SDL_AudioStream *astream = NULL;
    SDL_AudioDeviceID adev = 0;
    if (argc > 4) {
        if (strcmp(argv[4], "events") == 0) {
            selftest_events = 1;
        } else if (strcmp(argv[4], "live") != 0) {
            fprintf(stderr, "unknown argv[4] mode: %s\n", argv[4]);
            return 1;
        }
    }
    int gw = DEF_GRID_W, gh = DEF_GRID_H, scale = DEF_SCALE;
    unsigned char bg[3] = {16, 16, 24};
    Marker *markers = NULL;
    size_t n_markers = 0;
    Sprite *sprites = NULL;
    size_t n_sprites = 0;
    Sprite *floors = NULL;
    size_t n_floors = 0;
    Marker synthetic[2] = {{1, 1, 255, 64, 64}, {4, 2, 64, 255, 255}};
    int heap_markers = 0;

    if (spec) {
        if (read_spec(spec, &gw, &gh, &scale, bg, &markers, &n_markers,
                      &sprites, &n_sprites, &floors, &n_floors) != 0)
            return 1;
        heap_markers = 1;
    } else {
        markers = synthetic;
        n_markers = 2;
    }
    int win_w = gw * scale, win_h = gh * scale;

    unsigned int init_flags = SDL_INIT_VIDEO;
    {
        const char *ei_audio = getenv("EI_AUDIO");
        if (ei_audio && strcmp(ei_audio, "0") != 0) init_flags |= SDL_INIT_AUDIO;
    }
    if (!SDL_Init(init_flags)) {
        fprintf(stderr, "SDL_Init: %s\n", SDL_GetError());
        free(heap_markers ? markers : NULL); free_sprites(sprites, n_sprites); free_sprites(floors, n_floors);
        return 1;
    }
    SDL_Window *win = SDL_CreateWindow("Enemy Infestation (engine)",
                                       win_w, win_h, 0);
    if (!win) {
        fprintf(stderr, "CreateWindow: %s\n", SDL_GetError());
        SDL_Quit();
        free(heap_markers ? markers : NULL); free_sprites(sprites, n_sprites); free_sprites(floors, n_floors);
        return 1;
    }
    SDL_Renderer *ren = SDL_CreateRenderer(win, NULL);
    if (!ren) {
        fprintf(stderr, "CreateRenderer: %s\n", SDL_GetError());
        SDL_DestroyWindow(win);
        SDL_Quit();
        free(heap_markers ? markers : NULL); free_sprites(sprites, n_sprites); free_sprites(floors, n_floors);
        return 1;
    }
    if (make_textures(ren, floors, n_floors) != 0) goto fail;
    if (make_textures(ren, sprites, n_sprites) != 0) goto fail;
    if (init_flags & SDL_INIT_AUDIO) {
        SDL_AudioSpec want = {SDL_AUDIO_U8, 1, 22050};
        adev = SDL_OpenAudioDevice(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &want);
        if (!adev) {
            fprintf(stderr, "audio unavailable: %s\n", SDL_GetError());
        } else {
            astream = SDL_CreateAudioStream(&want, &want);
            if (!astream || !SDL_BindAudioStreams(adev, &astream, 1)) {
                fprintf(stderr, "audio unavailable: %s\n", SDL_GetError());
                if (astream) { SDL_DestroyAudioStream(astream); astream = NULL; }
                SDL_CloseAudioDevice(adev); adev = 0;
            }
        }
    }
    if (selftest_events) {
        SDL_Event sev;
        memset(&sev, 0, sizeof(sev));
        sev.type = SDL_EVENT_MOUSE_BUTTON_DOWN;
        sev.button.button = SDL_BUTTON_LEFT;
        sev.button.x = 26;
        sev.button.y = 14;
        SDL_PushEvent(&sev);
        memset(&sev, 0, sizeof(sev));
        sev.type = SDL_EVENT_KEY_DOWN;
        sev.key.key = SDLK_RETURN;
        SDL_PushEvent(&sev);
    }
    {
        long fi;
        int quit = 0;
        for (fi = 0; fi < frames && !quit; fi++) {
            if (spec && fi > 0) {
                int ngw, ngh, nscale;
                unsigned char nbg[3];
                Marker *nm = NULL;
                size_t nn = 0;
                Sprite *ns = NULL;
                size_t nsn = 0;
                Sprite *nf = NULL;
                size_t nfn = 0;
                free(markers);
                markers = NULL;
                free_sprites(sprites, n_sprites); free_sprites(floors, n_floors);
                sprites = NULL;
                n_sprites = 0;
                floors = NULL;
                n_floors = 0;
                if (read_spec(spec, &ngw, &ngh, &nscale, nbg, &nm, &nn,
                              &ns, &nsn, &nf, &nfn) != 0)
                    goto fail;
                markers = nm;
                n_markers = nn;
                sprites = ns;
                n_sprites = nsn;
                floors = nf;
                n_floors = nfn;
                heap_markers = 1;
                if (ngw * nscale != win_w || ngh * nscale != win_h) {
                    fprintf(stderr, "spec dims changed mid-loop\n");
                    goto fail;
                }
                scale = nscale;
                bg[0] = nbg[0]; bg[1] = nbg[1]; bg[2] = nbg[2];
                if (make_textures(ren, floors, n_floors) != 0)
                    goto fail;
                if (make_textures(ren, sprites, n_sprites) != 0)
                    goto fail;
            }
            {
                SDL_Event ev;
                while (SDL_PollEvent(&ev)) {
                    if (ev.type == SDL_EVENT_QUIT) {
                        quit = 1;
                    } else if (ev.type == SDL_EVENT_MOUSE_BUTTON_DOWN) {
                        printf("event mouse %.0f %.0f %d\n",
                               (double)ev.button.x, (double)ev.button.y,
                               (int)ev.button.button);
                        fflush(stdout);
                    } else if (ev.type == SDL_EVENT_KEY_DOWN) {
                        printf("event key %d\n", (int)ev.key.key);
                        fflush(stdout);
                    }
                }
            }
            SDL_SetRenderDrawColor(ren, bg[0], bg[1], bg[2], 255);
            SDL_RenderClear(ren);
            {
                size_t i;
                for (i = 0; i < n_floors; i++) {
                    SDL_FRect dst = {(float)floors[i].x, (float)floors[i].y,
                                     (float)floors[i].w, (float)floors[i].h};
                    if (!SDL_RenderTexture(ren, floors[i].tex, NULL, &dst))
                        goto fail;
                }
                for (i = 0; i < n_markers; i++) {
                    if (marker(ren, markers[i].x, markers[i].y, scale,
                               markers[i].r, markers[i].g, markers[i].b) != 0)
                        goto fail;
                }
                for (i = 0; i < n_sprites; i++) {
                    SDL_FRect dst = {(float)sprites[i].x, (float)sprites[i].y,
                                     (float)sprites[i].w, (float)sprites[i].h};
                    if (!SDL_RenderTexture(ren, sprites[i].tex, NULL, &dst))
                        goto fail;
                }
            }
            if (astream && g_sound) {
                if (SDL_PutAudioStreamData(astream, g_sound, (int)g_sound_len))
                    fprintf(stderr, "sound queued %zu bytes\n", g_sound_len);
                else
                    fprintf(stderr, "sound queue failed: %s\n", SDL_GetError());
                fflush(stderr);
                free(g_sound); g_sound = NULL; g_sound_len = 0;
            }
            SDL_RenderPresent(ren);
            printf("frame %ld/%ld presented %dx%d\n", fi + 1, frames,
                   win_w, win_h);
            fflush(stdout);
            if (fi + 1 < frames) SDL_Delay(16);
        }
    }

    {
        /* SDL3: RenderReadPixels returns an SDL_Surface; convert to
         * RGB24 and copy rows honouring surface pitch. */
        SDL_Surface *frame = SDL_RenderReadPixels(ren, NULL);
        if (!frame) {
            fprintf(stderr, "ReadPixels: %s\n", SDL_GetError());
            goto fail;
        }
        SDL_Surface *rgb = SDL_ConvertSurface(frame, SDL_PIXELFORMAT_RGB24);
        SDL_DestroySurface(frame);
        if (!rgb) {
            fprintf(stderr, "ConvertSurface: %s\n", SDL_GetError());
            goto fail;
        }
        FILE *f = fopen(out, "wb");
        if (!f) { perror("fopen"); SDL_DestroySurface(rgb); goto fail; }
        fprintf(f, "P6\n%d %d\n255\n", win_w, win_h);
        {
            const unsigned char *src = (const unsigned char *)rgb->pixels;
            int row;
            for (row = 0; row < rgb->h; row++)
                fwrite(src + (size_t)row * rgb->pitch, 1,
                       (size_t)rgb->w * 3, f);
        }
        fclose(f);
        SDL_DestroySurface(rgb);
    }
    {
        int v = SDL_GetVersion();
        printf("SDL3 %d.%d.%d frame ok %dx%d -> %s\n",
               SDL_VERSIONNUM_MAJOR(v), SDL_VERSIONNUM_MINOR(v),
               SDL_VERSIONNUM_MICRO(v), win_w, win_h, out);
        fflush(stdout);
    }
    if (astream) SDL_DestroyAudioStream(astream);
    if (adev) SDL_CloseAudioDevice(adev);
    free(g_sound); g_sound = NULL;
    SDL_DestroyRenderer(ren);
    SDL_DestroyWindow(win);
    SDL_Quit();
    free(heap_markers ? markers : NULL); free_sprites(sprites, n_sprites); free_sprites(floors, n_floors);
    return 0;
fail:
    if (astream) SDL_DestroyAudioStream(astream);
    if (adev) SDL_CloseAudioDevice(adev);
    free(g_sound); g_sound = NULL;
    SDL_DestroyRenderer(ren);
    SDL_DestroyWindow(win);
    SDL_Quit();
    free(heap_markers ? markers : NULL); free_sprites(sprites, n_sprites); free_sprites(floors, n_floors);
    return 1;
}
