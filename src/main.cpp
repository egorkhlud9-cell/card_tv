#include <SDL.h>
#include <SDL_ttf.h>
#include <algorithm>
#include <ctime>
#include <string>
#include <vector>

struct Item { std::string title, sub, tag; SDL_Color color; };
static SDL_Color C(int r,int g,int b,int a=255){return SDL_Color{(Uint8)r,(Uint8)g,(Uint8)b,(Uint8)a};}
class TV {
 SDL_Window* w{}; SDL_Renderer* r{}; TTF_Font *font{}, *small{}, *large{};
 int sw=1920,sh=1080,focus=0,section=0; bool running=true;
 std::vector<std::string> nav{"Home","Discover","Apps","Library","Settings"};
 std::vector<Item> items{
  {"Continue watching","Pick up where you left off","RESUME",C(28,66,92)},
  {"YouTube","Videos, music and creators","APP",C(110,40,36)},
  {"Your media","Play files from this device","LOCAL",C(44,76,65)},
  {"Discover","Find something worth watching","EXPLORE",C(74,54,93)}
 };
 void rect(int x,int y,int a,int b,SDL_Color c,int radius=0){
  SDL_SetRenderDrawColor(r,c.r,c.g,c.b,c.a);
  if(radius<=0){SDL_Rect q{x,y,a,b};SDL_RenderFillRect(r,&q);return;}
  for(int i=0;i<radius;i++){SDL_Rect q{x+i,y+i,a-2*i,b-2*i};SDL_RenderDrawRect(r,&q);}
  SDL_Rect q{x+radius,y,a-2*radius,b};SDL_RenderFillRect(r,&q);
 }
 void text(const std::string& s,int x,int y,TTF_Font* f,SDL_Color c){
  if(!f)return; SDL_Surface* z=TTF_RenderUTF8_Blended(f,s.c_str(),c); if(!z)return;
  SDL_Texture* t=SDL_CreateTextureFromSurface(r,z); SDL_Rect d{x,y,z->w,z->h}; SDL_RenderCopy(r,t,nullptr,&d); SDL_DestroyTexture(t); SDL_FreeSurface(z);
 }
 void draw(){
  SDL_SetRenderDrawColor(r,7,9,14,255); SDL_RenderClear(r);
  // atmospheric hero backdrop
  for(int i=0;i<sh;i+=4){int v=13+(int)(15.0*(1.0-(double)i/sh)); rect(0,i,sw,4,C(9+v/4,13+v/4,22+v/3));}
  rect(0,0,300,sh,C(9,12,18,245));
  text("ZERO",54,48,large,C(244,246,250)); text("TV",178,48,large,C(125,170,255));
  text("SMART ENTERTAINMENT",56,104,small,C(106,119,140));
  for(int i=0;i<(int)nav.size();++i){
   int y=220+i*78; bool on=section==i;
   if(on) rect(28,y-12,244,56,C(31,42,60),10);
   text(nav[i],62,y, font, on?C(246,248,255):C(145,154,170));
   if(on) rect(28,y-12,4,56,C(117,160,255));
  }
  text("CONNECTED DISPLAY",58,sh-112,small,C(90,105,125));
  text("PHILIPS  •  1080p / 60",58,sh-82,small,C(168,181,201));
  int x=360;
  text("TUESDAY  •  YOUR SPACE",x,66,small,C(139,157,184));
  time_t now=time(nullptr); tm* lt=localtime(&now); char clock[16]; strftime(clock,sizeof(clock),"%H:%M",lt);
  text(clock,sw-230,48,large,C(245,247,252));
  text(section==0?"Good evening.":nav[section]+".",x,128,large,C(248,249,252));
  text("Everything you love, in one place.",x,198,font,C(156,169,189));
  // hero panel
  rect(x,270,sw-x-100,300,C(20,29,43),18);
  rect(x+2,272,sw-x-104,296,C(22,35,53),16);
  rect(x+42,312,6,214,C(116,158,255));
  text("ZERO TV",x+76,326,small,C(139,169,230));
  text("Entertainment,",x+76,370,large,C(249,250,253));
  text("without the noise.",x+76,426,large,C(249,250,253));
  text("Your screen. Your rules.",x+80,492,font,C(165,180,202));
  text("FEATURED",x,622,small,C(139,157,184));
  int cardW=330, gap=26, cy=670;
  for(int i=0;i<(int)items.size();++i){
   int cx=x+i*(cardW+gap); bool selected=focus==i;
   rect(cx,cy,cardW,230,selected?C(45,59,82):C(23,30,43),14);
   rect(cx+12,cy+12,cardW-24,126,items[i].color,10);
   // subtle graphic mark
   rect(cx+34,cy+36,4,76,C(235,240,255,190));
   text(items[i].tag,cx+56,cy+48,small,C(239,242,250));
   text(items[i].title,cx+22,cy+154,font,C(245,247,251));
   text(items[i].sub,cx+22,cy+190,small,C(155,168,188));
   if(selected) rect(cx,cy,cardW,230,C(125,165,255),14);
   if(selected) rect(cx+3,cy+3,cardW-6,224,C(45,59,82),12);
  }
  text("↑  ↓  Navigate     ENTER  Select     ESC  Exit",x,sh-54,small,C(111,126,149));
  SDL_RenderPresent(r);
 }
public:
 bool init(){
  if(SDL_Init(SDL_INIT_VIDEO|SDL_INIT_EVENTS)!=0) {
   SDL_Log("SDL initialization failed: %s", SDL_GetError());
   return false;
  }
  if(TTF_Init()!=0) {
   SDL_Log("SDL_ttf initialization failed: %s", TTF_GetError());
   return false;
  }
  w=SDL_CreateWindow("ZERO TV",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,sw,sh,SDL_WINDOW_FULLSCREEN_DESKTOP|SDL_WINDOW_ALLOW_HIGHDPI);
  if(!w) {
   SDL_Log("Fullscreen window failed: %s", SDL_GetError());
   w=SDL_CreateWindow("ZERO TV",SDL_WINDOWPOS_CENTERED,SDL_WINDOWPOS_CENTERED,1280,720,SDL_WINDOW_RESIZABLE);
  }
  if(!w) {
   SDL_Log("Window creation failed: %s", SDL_GetError());
   return false;
  }
  // Use SDL's software renderer on this Raspberry Pi/Mesa stack.
  // The accelerated Wayland/EGL path currently crashes in Mesa's DRI2 image query.
  SDL_SetHint(SDL_HINT_RENDER_DRIVER,"software");
  r=SDL_CreateRenderer(w,-1,SDL_RENDERER_SOFTWARE);
  if(!r) {
   SDL_Log("Software renderer creation failed: %s", SDL_GetError());
   return false;
  }
  if(!r) {
   SDL_Log("Renderer creation failed: %s", SDL_GetError());
   return false;
  }
  SDL_GetRendererOutputSize(r,&sw,&sh);
  const char* paths[]={"/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf","/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"};
  for(auto p:paths)if(!font){font=TTF_OpenFont(p,27);small=TTF_OpenFont(p,19);large=TTF_OpenFont(p,52);}
  if(!font)return false;
  return true;
 }
 int loop(){
  while(running){SDL_Event e; while(SDL_PollEvent(&e)){
   if(e.type==SDL_QUIT)running=false;
   if(e.type==SDL_KEYDOWN){switch(e.key.keysym.sym){
    case SDLK_ESCAPE: running=false; break;
    case SDLK_LEFT: section=(section+nav.size()-1)%nav.size(); break;
    case SDLK_RIGHT: section=(section+1)%nav.size(); break;
    case SDLK_UP: focus=(focus+items.size()-1)%items.size(); break;
    case SDLK_DOWN: focus=(focus+1)%items.size(); break;
    case SDLK_RETURN: if(focus==1) SDL_OpenURL("https://www.youtube.com/tv"); else if(focus==2) SDL_OpenURL("file:///home"); break;
   }}
  } draw(); SDL_Delay(8);}
  return 0;
 }
 ~TV(){if(large)TTF_CloseFont(large);if(small)TTF_CloseFont(small);if(font)TTF_CloseFont(font);if(r)SDL_DestroyRenderer(r);if(w)SDL_DestroyWindow(w);TTF_Quit();SDL_Quit();}
};
int main(){TV app;if(!app.init())return 2;return app.loop();}
