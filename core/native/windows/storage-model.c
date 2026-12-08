/* Test-only Microsoft x64 ABI models, executed on Linux. Not linked into PE files.
 * Validate ABI/flags/structures, use real files, and force short positive transfers.
 * This is not a Windows OS implementation or evidence of Windows execution.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define MS __attribute__((ms_abi))
typedef struct { uint16_t length, maximum; uint32_t pad; uint16_t *buffer; } Unicode;
typedef struct { uint32_t length,pad; void *root; Unicode *name; uint32_t attributes,pad2; void *security,*qos; } Object;
typedef struct { uint64_t status, information; } Io;
typedef struct Handle { int fd,remove; DIR *scan; struct Handle *root; char name[32]; } Handle;
extern uintptr_t file_root;
extern int64_t state[];
extern void storage_abi_check(void);
static unsigned handles;
static int fail(const char *op) { const char *s=getenv("AX_STORAGE_MODEL_FAIL"); return s && !strcmp(s,op); }
static Handle *new_handle(int fd) { Handle *h=calloc(1,sizeof *h); assert(h); h->fd=fd; handles++; return h; }
static void name_from_unicode(char *out, Unicode *u) {
 assert(u && u->length==u->maximum && u->length>=10 && u->length<=26 && !(u->length&1));
 unsigned n=u->length/2;
 for(unsigned i=0;i<n;i++) { assert(u->buffer[i]<128); out[i]=(char)u->buffer[i]; }
 out[n]=0;
 assert(!strcmp(out+n-4,".axw"));
 assert(n==5 || out[0]!='0');
 for(unsigned i=0;i<n-4;i++)assert(out[i]>='0' && out[i]<='9');
}
static int32_t MS model_create(void **out,uint32_t access,Object *o,Io *io,void *alloc,
 uint32_t attrs,uint32_t share,uint32_t disposition,uint32_t options,void *ea,uint32_t ealen) {
 assert(out && o && io && !alloc && attrs==0x80 && !share && !ea && !ealen);
 assert(o->length==48 && o->root==(void *)file_root && o->attributes==0x40 && !o->security && !o->qos);
 assert(options==0x200020); /* no final reparse traversal, synchronous */
 assert(access==0x100081 || access==0x100083 || access==0x110080);
 assert(disposition==(access==0x100083 ? 3u:1u));
 char name[32]; name_from_unicode(name,o->name);
 Handle *root=o->root;
 int flags=access==0x100083 ? O_RDWR|O_CREAT:O_RDONLY;
 if(access==0x110080) flags=O_PATH;
 int probe=openat(root->fd,name,O_PATH|O_CLOEXEC|O_NOFOLLOW);
 struct stat st; int islink=probe>=0 && !fstat(probe,&st) && S_ISLNK(st.st_mode);
 int fd;
 if(islink)fd=probe; /* Windows opens the reparse object itself, not its target. */
 else { if(probe>=0)close(probe); fd=openat(root->fd,name,flags|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK,0600); }
 if(fd<0) return (int32_t)0xc000000f;
 Handle *h=new_handle(fd); h->root=root; strcpy(h->name,name);
 *out=h; io->status=0; io->information=1;
 if(fail("create-info"))return 0x40000000;
 if(fail("create-pending"))return 0x103;
 return 0;
}
static uint32_t MS model_type(Handle *h) {
 struct stat st; assert(!fstat(h->fd,&st));
 return S_ISREG(st.st_mode)||S_ISDIR(st.st_mode)||S_ISLNK(st.st_mode) ? 1:3;
}
static int MS model_info(Handle *h,void *buffer) {
 struct stat st; assert(!fstat(h->fd,&st));
 uint32_t *p=buffer; memset(buffer,0,52);
 p[0]=S_ISDIR(st.st_mode)?0x10:0x80;
 if(S_ISLNK(st.st_mode))p[0]|=0x400;
 if(S_ISLNK(st.st_mode))st.st_size=0;
 p[8]=(uint64_t)st.st_size>>32; p[9]=(uint32_t)st.st_size; p[10]=(uint32_t)st.st_nlink;
 return 1;
}
static int MS model_close(Handle *h) {
 assert(h && handles);
 if(h->scan)closedir(h->scan);
 if(h->remove)assert(!unlinkat(h->root->fd,h->name,0));
 int result=close(h->fd)==0; free(h); handles--; return result;
}
static int MS model_seek(Handle *h,int64_t distance,int64_t *newpos,uint32_t method) {
 assert(!newpos && !method);
 if(fail("seek"))return 0;
 return lseek(h->fd,distance,SEEK_SET)==distance;
}
static int MS model_read(Handle *h,void *buffer,uint32_t n,uint32_t *done,void *overlap) {
 assert(!overlap && done && n>=1 && n<=8);
 if(fail("read")){*done=0;return 0;}
 ssize_t got=read(h->fd,buffer,n>3?3:n); /* deliberately short reads */
 *done=got>0?(uint32_t)got:0; return got>=0;
}
static int MS model_write(Handle *h,const void *buffer,uint32_t n,uint32_t *done,void *overlap) {
 assert(!overlap && done && n>=1 && n<=1024);
 if(fail("write")){*done=0;return 0;}
 /* Poison implicit filesystem extension to catch a missing explicit zero gap. */
 struct stat st; assert(!fstat(h->fd,&st));
 off_t at=lseek(h->fd,0,SEEK_CUR);
 if(at>st.st_size) {
  unsigned char poison[1024];memset(poison,0xa5,sizeof poison);
  for(off_t p=st.st_size;p<at;) {
   size_t count=(size_t)(at-p); if(count>sizeof poison)count=sizeof poison;
   ssize_t got=pwrite(h->fd,poison,count,p);assert(got>0);p+=got;
  }
 }
 ssize_t got=write(h->fd,buffer,n>3 && n<=8?3:n);
 *done=got>0?(uint32_t)got:0; return got>=0;
}
static int MS model_dispose(Handle *h,uint32_t klass,const void *buffer,uint32_t len) {
 assert(klass==4 && len==1 && *(const unsigned char *)buffer==1);
 if(fail("delete"))return 0;
 h->remove=1;return 1;
}
static int32_t MS model_query(Handle *h,void *event,void *apc,void *context,Io *io,
 void *buffer,uint32_t length,uint32_t klass,unsigned char single,void *pattern,unsigned char restart) {
 assert(h==(void *)file_root && !event && !apc && !context && io && length==3072);
 assert(klass==12 && !single && !pattern && restart<=1);
 if(fail("query"))return (int32_t)0xc0000001;
 if(restart && h->scan){closedir(h->scan);h->scan=NULL;}
 if(!h->scan){int fd=openat(h->fd,".",O_RDONLY|O_DIRECTORY|O_CLOEXEC);assert(fd>=0);h->scan=fdopendir(fd);assert(h->scan);}
 unsigned used=0,previous=0,records=0;
 memset(buffer,0,length);
 while(records<2) { /* force many batches independently of filesystem ordering */
  struct dirent *entry=readdir(h->scan);if(!entry)break;
  unsigned n=(unsigned)strlen(entry->d_name),size=(12+2*n+7)&~7u;
  assert(used+size<=length);
  unsigned char *p=(unsigned char *)buffer+used;
  if(records)memcpy((unsigned char *)buffer+previous,&(uint32_t){used-previous},4);
  memcpy(p+8,&(uint32_t){n*2},4);
  for(unsigned i=0;i<n;i++)memcpy(p+12+2*i,&(uint16_t){(unsigned char)entry->d_name[i]},2);
  previous=used;used+=size;records++;
 }
 io->status=0;io->information=used;
 if(fail("bad-record") && used)memcpy(buffer,&(uint32_t){4},4);
 return records?0:(int32_t)0x80000006;
}
#define IAT(name,func) void *iat_##name=(void *)(uintptr_t)&func
IAT(NtCreateFile,model_create); IAT(GetFileType,model_type);
IAT(GetFileInformationByHandle,model_info); IAT(CloseHandle,model_close);
IAT(SetFilePointerEx,model_seek); IAT(ReadFile,model_read); IAT(WriteFile,model_write);
IAT(SetFileInformationByHandle,model_dispose); IAT(NtQueryDirectoryFile,model_query);
int main(int argc,char **argv) {
 if(argc!=2)return 70;
 int fd=open(argv[1],O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
 struct stat st;
 if(fd<0 || fstat(fd,&st) || st.st_uid!=geteuid() || (st.st_mode&077))return 70;
 file_root=(uintptr_t)new_handle(fd);
 storage_abi_check();
 assert(handles==1); /* every operation closed its data handles */
 model_close((void *)file_root);
 return (int)state[32];
}
