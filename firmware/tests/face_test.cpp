// Runs the handheld's faces on a PC. From firmware/tests:
//   gcc -c ../arduino/figgy_handheld/state.c -o state.o
//   g++ -std=c++14 -Iarduino face_test.cpp state.o -o face_test && ./face_test
#undef NDEBUG
#include <cassert>
#include <cstdio>

#include "../arduino/figgy_handheld/faces.h"

constexpr uint16_t Display::PALETTE[16];  // C++14 needs these; the board's compiler does not
constexpr uint8_t Display::FONT[91][5];

static Display screen;

static size_t lit() {
  const auto &sent = SPIClass::sent();
  size_t count = 0;
  for (size_t i = 0; i < sent.size(); i += 2) count += sent[i] || sent[i + 1];
  return count;
}

static void every_face_draws_and_moves() {
  FacePainter painter(screen);
  for (int i = 0; i < FACE_COUNT; i++) {
    bool moved = false;
    std::vector<uint8_t> first;
    for (float t = 0; t < 15; t += 0.08f) {
      SPIClass::sent().clear();
      painter.draw((Face)i, t, max(0.0f, FacePainter::pretendVoice(t)));
      screen.show();
      assert(SPIClass::sent().size() == 160 * 128 * 2);
      assert(lit() > 300 && lit() < 160 * 128 / 2);
      if (first.empty()) first = SPIClass::sent();
      moved |= first != SPIClass::sent();
    }
    assert(moved);
  }
}

static void faces_follow_a_chat() {
  FacePicker picker;
  assert(picker.face == Face::LostPc);
  picker.update(FG_IDLE, false, false, 1000);
  assert(picker.face == Face::Unimpressed && picker.since == 1000);  // no burn without a reply
  picker.update(FG_LISTENING, false, false, 2000);
  assert(picker.face == Face::Listening);
  picker.update(FG_THINKING, false, false, 5000);
  assert(picker.face == Face::Thinking);
  picker.update(FG_SPEAKING, false, false, 9000);
  picker.update(FG_SPEAKING, false, false, 15000);
  assert(picker.face == Face::Roasting && picker.since == 9000);
  picker.update(FG_IDLE, false, false, 15080);
  assert(picker.face == Face::BurnLanded);
  picker.update(FG_IDLE, false, false, 15080 + FacePicker::BURN_MS);
  assert(picker.face == Face::Unimpressed);
  picker.update(FG_IDLE, false, false, 15080 + FacePicker::SLEEPY_AFTER_MS);
  assert(picker.face == Face::Sleepy);
  picker.update(FG_LISTENING, false, false, 200000);
  assert(picker.face == Face::Listening);
  picker.update(FG_OFFLINE, false, false, 201000);
  assert(picker.face == Face::LostPc);
}

static void a_stopped_reply_zips_it() {
  FacePicker picker;
  picker.update(FG_SPEAKING, false, false, 1000);
  picker.update(FG_THINKING, false, false, 1080);  // the PC's state can lag for a moment
  picker.update(FG_IDLE, true, false, 1160);
  assert(picker.face == Face::Zipped);
  picker.update(FG_IDLE, true, false, 1160 + FacePicker::ZIPPED_MS);
  assert(picker.face == Face::Unimpressed);
}

static void a_failed_question_gets_no_reaction() {
  FacePicker picker;
  picker.update(FG_SPEAKING, false, false, 1000);
  picker.update(FG_LISTENING, true, false, 2000);
  picker.update(FG_THINKING, false, false, 6000);
  picker.update(FG_IDLE, false, false, 20000);
  assert(picker.face == Face::Unimpressed);
}

static void volume_zero_keeps_it_zipped() {
  FacePicker picker;
  picker.update(FG_SPEAKING, false, true, 1000);
  assert(picker.face == Face::Zipped);
  picker.update(FG_IDLE, false, true, 500000);
  assert(picker.face == Face::Zipped);
  picker.update(FG_THINKING, false, true, 501000);
  assert(picker.face == Face::Thinking);
}

int main(int argc, char **argv) {
  screen.begin({}, false, false, 0, 0);
  if (argc == 2) {  // write every picture to a file, to compare or look at
    FILE *file = fopen(argv[1], "wb");
    FacePainter painter(screen);
    for (int i = 0; i < FACE_COUNT; i++) {
      for (int step = 0; step < 150; step++) {
        const float t = step * 0.0917f + 0.011f;
        SPIClass::sent().clear();
        painter.draw((Face)i, t, i == (int)Face::Listening ? 1 : max(0.0f, FacePainter::pretendVoice(t)));
        screen.show();
        fwrite(SPIClass::sent().data(), 1, SPIClass::sent().size(), file);
      }
    }
    return fclose(file);
  }
  every_face_draws_and_moves();
  faces_follow_a_chat();
  a_stopped_reply_zips_it();
  a_failed_question_gets_no_reaction();
  volume_zero_keeps_it_zipped();
  puts("face tests passed");
}
