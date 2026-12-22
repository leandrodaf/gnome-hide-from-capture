/* Reads a PipeWire screen cast the way OBS and browsers do on a GPU: it asks
 * for DMA-BUF buffers with explicit modifiers, imports each frame into GL and
 * reads the pixels back.
 *
 *   dmabuf_grab NODE SECONDS OUT.rgba
 *
 * Runs for SECONDS, then writes the last frame as raw RGBA and prints one
 * line: "type=dmabuf|memory modifier=0x... width=W height=H frames=N".
 * Exits with 3 when the stream did not use DMA-BUF and with 4 when no usable
 * frame arrived.
 */

#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <drm_fourcc.h>
#include <gbm.h>

#include <pipewire/pipewire.h>
#include <spa/param/video/format-utils.h>
#include <spa/pod/builder.h>

#define MAX_MODIFIERS 64

struct grab {
  struct pw_main_loop *loop;
  struct pw_stream *stream;
  struct spa_hook listener;

  EGLDisplay egl;
  uint64_t modifiers[MAX_MODIFIERS];
  int n_modifiers;

  struct spa_video_info_raw format;
  bool has_modifier;
  uint64_t modifier;

  uint8_t *pixels;
  int width, height;
  int frames;
  bool dmabuf;
};

static PFNEGLQUERYDMABUFMODIFIERSEXTPROC query_modifiers;
static PFNGLEGLIMAGETARGETTEXTURE2DOESPROC image_target_texture;

static void
die (const char *what)
{
  fprintf (stderr, "dmabuf_grab: %s (EGL 0x%x)\n", what, eglGetError ());
  exit (2);
}

static void
init_gl (struct grab *grab)
{
  static const EGLint config_attrs[] = {
    EGL_SURFACE_TYPE, 0, EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_NONE,
  };
  static const EGLint context_attrs[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
  const char *node = getenv ("DMABUF_GRAB_DEVICE");
  int fd = open (node ? node : "/dev/dri/renderD128", O_RDWR | O_CLOEXEC);
  struct gbm_device *gbm;
  EGLConfig config = NULL;
  EGLContext context;
  EGLint n = 0, count = 0;
  EGLBoolean external[MAX_MODIFIERS];

  if (fd < 0)
    die ("cannot open the render node");
  gbm = gbm_create_device (fd);
  if (!gbm)
    die ("no GBM device");

  grab->egl = eglGetPlatformDisplay (EGL_PLATFORM_GBM_KHR, gbm, NULL);
  if (grab->egl == EGL_NO_DISPLAY || !eglInitialize (grab->egl, NULL, NULL))
    die ("no EGL display on the GBM device");
  if (!eglBindAPI (EGL_OPENGL_ES_API))
    die ("no GLES");
  eglChooseConfig (grab->egl, config_attrs, &config, 1, &n);
  context = eglCreateContext (grab->egl, n ? config : EGL_NO_CONFIG_KHR,
                              EGL_NO_CONTEXT, context_attrs);
  if (context == EGL_NO_CONTEXT)
    die ("no GL context");
  if (!eglMakeCurrent (grab->egl, EGL_NO_SURFACE, EGL_NO_SURFACE, context))
    die ("cannot use the GL context without a surface");

  query_modifiers = (void *) eglGetProcAddress ("eglQueryDmaBufModifiersEXT");
  image_target_texture = (void *) eglGetProcAddress ("glEGLImageTargetTexture2DOES");
  if (!query_modifiers || !image_target_texture)
    die ("the GL driver cannot import DMA-BUFs");

  if (!query_modifiers (grab->egl, DRM_FORMAT_XRGB8888, MAX_MODIFIERS,
                        (EGLuint64KHR *) grab->modifiers, external, &count))
    die ("cannot list DMA-BUF modifiers");
  grab->n_modifiers = count;

  fprintf (stderr, "dmabuf_grab: GL renderer: %s, %d modifiers\n",
           glGetString (GL_RENDERER), count);
}

static void
read_dmabuf (struct grab *grab, struct spa_buffer *buffer)
{
  EGLint attrs[64];
  int i = 0;
  EGLImage image;
  GLuint texture, framebuffer;

  attrs[i++] = EGL_WIDTH;
  attrs[i++] = grab->width;
  attrs[i++] = EGL_HEIGHT;
  attrs[i++] = grab->height;
  attrs[i++] = EGL_LINUX_DRM_FOURCC_EXT;
  attrs[i++] = DRM_FORMAT_XRGB8888;

  for (uint32_t plane = 0; plane < buffer->n_datas && plane < 4; plane++)
    {
      static const EGLint names[4][5] = {
        { EGL_DMA_BUF_PLANE0_FD_EXT, EGL_DMA_BUF_PLANE0_OFFSET_EXT,
          EGL_DMA_BUF_PLANE0_PITCH_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT,
          EGL_DMA_BUF_PLANE0_MODIFIER_HI_EXT },
        { EGL_DMA_BUF_PLANE1_FD_EXT, EGL_DMA_BUF_PLANE1_OFFSET_EXT,
          EGL_DMA_BUF_PLANE1_PITCH_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_LO_EXT,
          EGL_DMA_BUF_PLANE1_MODIFIER_HI_EXT },
        { EGL_DMA_BUF_PLANE2_FD_EXT, EGL_DMA_BUF_PLANE2_OFFSET_EXT,
          EGL_DMA_BUF_PLANE2_PITCH_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_LO_EXT,
          EGL_DMA_BUF_PLANE2_MODIFIER_HI_EXT },
        { EGL_DMA_BUF_PLANE3_FD_EXT, EGL_DMA_BUF_PLANE3_OFFSET_EXT,
          EGL_DMA_BUF_PLANE3_PITCH_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_LO_EXT,
          EGL_DMA_BUF_PLANE3_MODIFIER_HI_EXT },
      };
      struct spa_data *data = &buffer->datas[plane];

      attrs[i++] = names[plane][0];
      attrs[i++] = data->fd;
      attrs[i++] = names[plane][1];
      attrs[i++] = data->chunk->offset;
      attrs[i++] = names[plane][2];
      attrs[i++] = data->chunk->stride;
      if (grab->modifier != DRM_FORMAT_MOD_INVALID)
        {
          attrs[i++] = names[plane][3];
          attrs[i++] = grab->modifier & 0xffffffff;
          attrs[i++] = names[plane][4];
          attrs[i++] = grab->modifier >> 32;
        }
    }
  attrs[i++] = EGL_NONE;

  image = ((PFNEGLCREATEIMAGEKHRPROC) eglGetProcAddress ("eglCreateImageKHR"))
            (grab->egl, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, attrs);
  if (image == EGL_NO_IMAGE)
    die ("the GL driver refused the frame's DMA-BUF");

  glGenTextures (1, &texture);
  glBindTexture (GL_TEXTURE_2D, texture);
  glTexParameteri (GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
  glTexParameteri (GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
  image_target_texture (GL_TEXTURE_2D, image);

  glGenFramebuffers (1, &framebuffer);
  glBindFramebuffer (GL_FRAMEBUFFER, framebuffer);
  glFramebufferTexture2D (GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D,
                          texture, 0);
  if (glCheckFramebufferStatus (GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
    die ("cannot read back the imported frame");

  glPixelStorei (GL_PACK_ALIGNMENT, 1);
  glReadPixels (0, 0, grab->width, grab->height, GL_RGBA, GL_UNSIGNED_BYTE,
                grab->pixels);
  if (glGetError () != GL_NO_ERROR)
    die ("glReadPixels failed");

  glBindFramebuffer (GL_FRAMEBUFFER, 0);
  glDeleteFramebuffers (1, &framebuffer);
  glDeleteTextures (1, &texture);
  ((PFNEGLDESTROYIMAGEKHRPROC) eglGetProcAddress ("eglDestroyImageKHR"))
    (grab->egl, image);
}

static void
read_memory (struct grab *grab, struct spa_buffer *buffer)
{
  struct spa_data *data = &buffer->datas[0];
  const uint8_t *source = data->data;
  int stride = data->chunk->stride;

  for (int y = 0; y < grab->height; y++)
    for (int x = 0; x < grab->width; x++)
      {
        const uint8_t *in = source + y * stride + x * 4; /* BGRx */
        uint8_t *out = grab->pixels + (y * grab->width + x) * 4;

        out[0] = in[2];
        out[1] = in[1];
        out[2] = in[0];
        out[3] = 255;
      }
}

static void
on_process (void *user_data)
{
  struct grab *grab = user_data;
  struct pw_buffer *buffer = NULL, *newer;

  while ((newer = pw_stream_dequeue_buffer (grab->stream)))
    {
      if (buffer)
        pw_stream_queue_buffer (grab->stream, buffer);
      buffer = newer;
    }
  if (!buffer)
    return;

  if (buffer->buffer->n_datas > 0 && grab->pixels)
    {
      struct spa_data *data = &buffer->buffer->datas[0];

      if (getenv ("DMABUF_GRAB_DEBUG"))
        fprintf (stderr, "dmabuf_grab: buffer type=%u size=%u flags=0x%x data=%p\n",
                 data->type, data->chunk->size, data->chunk->flags, data->data);

      /* A buffer with no size only carries cursor or timing metadata. Now
       * and then the first buffer after connecting arrives with no valid
       * type, with or without hidden windows; like other clients, skip it. */
      if (data->type == SPA_DATA_DmaBuf)
        {
          grab->dmabuf = true;
          read_dmabuf (grab, buffer->buffer);
          grab->frames++;
        }
      else if ((data->type == SPA_DATA_MemFd || data->type == SPA_DATA_MemPtr) &&
               data->data && data->chunk->size > 0)
        {
          grab->dmabuf = false;
          read_memory (grab, buffer->buffer);
          grab->frames++;
        }
    }

  pw_stream_queue_buffer (grab->stream, buffer);
}

static void
on_param_changed (void *user_data, uint32_t id, const struct spa_pod *param)
{
  struct grab *grab = user_data;
  const struct spa_pod_prop *modifier;
  uint8_t storage[1024];
  struct spa_pod_builder builder = SPA_POD_BUILDER_INIT (storage, sizeof storage);
  const struct spa_pod *params[1];
  int types;

  if (!param || id != SPA_PARAM_Format)
    return;
  if (spa_format_video_raw_parse (param, &grab->format) < 0)
    return;

  modifier = spa_pod_find_prop (param, NULL, SPA_FORMAT_VIDEO_modifier);
  if (getenv ("DMABUF_GRAB_DEBUG"))
    fprintf (stderr, "dmabuf_grab: format modifier=%s%s 0x%llx\n",
             modifier ? "yes" : "no",
             modifier && (modifier->flags & SPA_POD_PROP_FLAG_DONT_FIXATE) ? " (open)" : "",
             (unsigned long long) grab->format.modifier);
  /* The producer still has to pick one modifier; it will call again. */
  if (modifier && (modifier->flags & SPA_POD_PROP_FLAG_DONT_FIXATE))
    return;

  grab->has_modifier = modifier != NULL;
  grab->modifier = grab->format.modifier;
  grab->width = grab->format.size.width;
  grab->height = grab->format.size.height;
  free (grab->pixels);
  grab->pixels = calloc (4, (size_t) grab->width * grab->height);

  types = grab->has_modifier ? (1 << SPA_DATA_DmaBuf)
                             : (1 << SPA_DATA_MemPtr) | (1 << SPA_DATA_MemFd);
  params[0] = spa_pod_builder_add_object (
    &builder, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers,
    SPA_PARAM_BUFFERS_dataType, SPA_POD_Int (types));
  pw_stream_update_params (grab->stream, params, 1);
}

static const struct pw_stream_events stream_events = {
  PW_VERSION_STREAM_EVENTS,
  .param_changed = on_param_changed,
  .process = on_process,
};

static const struct spa_pod *
build_format (struct spa_pod_builder *builder, struct grab *grab, bool modifiers)
{
  struct spa_pod_frame object, choice;

  spa_pod_builder_push_object (builder, &object, SPA_TYPE_OBJECT_Format,
                               SPA_PARAM_EnumFormat);
  spa_pod_builder_add (builder,
                       SPA_FORMAT_mediaType, SPA_POD_Id (SPA_MEDIA_TYPE_video),
                       SPA_FORMAT_mediaSubtype, SPA_POD_Id (SPA_MEDIA_SUBTYPE_raw),
                       SPA_FORMAT_VIDEO_format, SPA_POD_Id (SPA_VIDEO_FORMAT_BGRx),
                       0);
  if (modifiers)
    {
      spa_pod_builder_prop (builder, SPA_FORMAT_VIDEO_modifier,
                            SPA_POD_PROP_FLAG_MANDATORY | SPA_POD_PROP_FLAG_DONT_FIXATE);
      spa_pod_builder_push_choice (builder, &choice, SPA_CHOICE_Enum, 0);
      spa_pod_builder_long (builder, grab->modifiers[0]);
      for (int i = 0; i < grab->n_modifiers; i++)
        spa_pod_builder_long (builder, grab->modifiers[i]);
      spa_pod_builder_pop (builder, &choice);
    }
  spa_pod_builder_add (builder,
                       SPA_FORMAT_VIDEO_size,
                       SPA_POD_CHOICE_RANGE_Rectangle (&SPA_RECTANGLE (1280, 720),
                                                       &SPA_RECTANGLE (1, 1),
                                                       &SPA_RECTANGLE (16384, 16384)),
                       SPA_FORMAT_VIDEO_framerate,
                       SPA_POD_CHOICE_RANGE_Fraction (&SPA_FRACTION (60, 1),
                                                      &SPA_FRACTION (0, 1),
                                                      &SPA_FRACTION (360, 1)),
                       0);
  return spa_pod_builder_pop (builder, &object);
}

static void
on_timeout (void *user_data, uint64_t expirations)
{
  struct grab *grab = user_data;

  pw_main_loop_quit (grab->loop);
}

int
main (int argc, char **argv)
{
  struct grab grab = { 0 };
  uint8_t storage[4096];
  struct spa_pod_builder builder = SPA_POD_BUILDER_INIT (storage, sizeof storage);
  const struct spa_pod *params[2];
  int n_params = 0;
  struct spa_source *timer;
  struct timespec timeout = { 0 };
  double seconds;
  FILE *out;

  if (argc != 4)
    {
      fprintf (stderr, "usage: %s NODE SECONDS OUT.rgba\n", argv[0]);
      return 2;
    }
  seconds = atof (argv[2]);

  init_gl (&grab);

  pw_init (NULL, NULL);
  grab.loop = pw_main_loop_new (NULL);
  grab.stream = pw_stream_new_simple (
    pw_main_loop_get_loop (grab.loop), "dmabuf-grab",
    pw_properties_new (PW_KEY_MEDIA_TYPE, "Video",
                       PW_KEY_MEDIA_CATEGORY, "Capture",
                       PW_KEY_MEDIA_ROLE, "Screen", NULL),
    &stream_events, &grab);

  /* Like OBS: DMA-BUF with modifiers first, plain memory as the fallback. */
  if (grab.n_modifiers > 0 && !getenv ("DMABUF_GRAB_NO_DMABUF"))
    params[n_params++] = build_format (&builder, &grab, true);
  params[n_params++] = build_format (&builder, &grab, false);

  if (pw_stream_connect (grab.stream, PW_DIRECTION_INPUT, atoi (argv[1]),
                         PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS,
                         params, n_params) < 0)
    die ("cannot connect to the PipeWire node");

  timer = pw_loop_add_timer (pw_main_loop_get_loop (grab.loop), on_timeout, &grab);
  timeout.tv_sec = (time_t) seconds;
  timeout.tv_nsec = (long) ((seconds - (time_t) seconds) * 1e9);
  pw_loop_update_timer (pw_main_loop_get_loop (grab.loop), timer, &timeout, NULL, false);

  pw_main_loop_run (grab.loop);

  if (grab.frames == 0)
    {
      fprintf (stderr, "dmabuf_grab: no frame arrived\n");
      return 4;
    }

  out = fopen (argv[3], "wb");
  if (!out || fwrite (grab.pixels, 4, (size_t) grab.width * grab.height, out)
                != (size_t) grab.width * grab.height)
    die ("cannot write the frame");
  fclose (out);

  printf ("type=%s modifier=0x%llx width=%d height=%d frames=%d\n",
          grab.dmabuf ? "dmabuf" : "memory",
          (unsigned long long) grab.modifier, grab.width, grab.height, grab.frames);

  pw_stream_destroy (grab.stream);
  pw_main_loop_destroy (grab.loop);
  return grab.dmabuf ? 0 : 3;
}
