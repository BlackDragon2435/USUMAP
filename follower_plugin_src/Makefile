#---------------------------------------------------------------------------------
# USUM Follower - CTRPluginFramework .3gx build.
# Adapted from the CTRPF TestPlugin template (see LICENSE-ctrpf-template.txt).
#
#   make            -> USUMFollower.3gx (release) and USUMFollower-debug.3gx
#   make host-test  -> builds and runs the portable unit tests with the host g++
#
# Requirements: devkitARM + libctru + libctrpf + 3gxtool (see README.md).
#---------------------------------------------------------------------------------
.SUFFIXES:

export TOPDIR ?= $(CURDIR)

TARGET		:=	USUMFollower
INCLUDES	:=	include
SOURCES		:=	src
PSF			:=	$(TARGET).plgInfo

HOST_CXX	?=	g++
HOST_OUT	?=	$(CURDIR)/host-build

ifneq ($(MAKECMDGOALS),host-test)

ifeq ($(strip $(DEVKITARM)),)
$(error "Please set DEVKITARM in your environment. export DEVKITARM=<path to>devkitARM")
endif

include $(DEVKITARM)/3ds_rules

CTRPFLIB	?=	$(DEVKITPRO)/libctrpf

#---------------------------------------------------------------------------------
# options for code generation
#---------------------------------------------------------------------------------
ARCH	:=	-march=armv6k -mtune=mpcore -mfloat-abi=hard -mtp=soft

CFLAGS	:=	-mword-relocations \
			-ffunction-sections -fdata-sections -fno-strict-aliasing \
			-Wall -Wextra \
			$(ARCH) $(BUILD_CFLAGS) $(G)

CFLAGS		+=	$(INCLUDE) -D__3DS__ $(DEFINES)

CXXFLAGS	:=	$(CFLAGS) -fno-rtti -fno-exceptions -std=gnu++17

ASFLAGS		:=	$(ARCH) $(G)
LDFLAGS		:=	-T $(TOPDIR)/3gx.ld $(ARCH) -Os -Wl,$(WL)--gc-sections,--section-start,.text=0x07000100

LIBS		:=	$(BUILD_LIBS) -lm
LIBDIRS		:=	$(CTRPFLIB) $(CTRULIB) $(PORTLIBS)

ifneq ($(BUILD),$(notdir $(CURDIR)))
#---------------------------------------------------------------------------------
export VPATH	:=	$(foreach dir,$(SOURCES),$(CURDIR)/$(dir))

export DEPSDIR	:=	$(CURDIR)/$(BUILD)

CFILES			:=	$(foreach dir,$(SOURCES),$(notdir $(wildcard $(dir)/*.c)))
CPPFILES		:=	$(foreach dir,$(SOURCES),$(notdir $(wildcard $(dir)/*.cpp)))
SFILES			:=	$(foreach dir,$(SOURCES),$(notdir $(wildcard $(dir)/*.s)))

export LD		:=	$(CXX)
export OFILES	:=	$(CPPFILES:.cpp=.o) $(CFILES:.c=.o) $(SFILES:.s=.o)

export INCLUDE	:=	$(foreach dir,$(INCLUDES),-I$(CURDIR)/$(dir)) \
					$(foreach dir,$(LIBDIRS),-I$(dir)/include) \
					-I$(CURDIR)/$(BUILD)

export LIBPATHS	:=	$(foreach dir,$(LIBDIRS),-L $(dir)/lib)

.PHONY: clean all

all: $(TARGET).3gx $(TARGET)-debug.3gx

release:
	@[ -d $@ ] || mkdir -p $@

debug:
	@[ -d $@ ] || mkdir -p $@

$(TARGET).3gx : release
	@$(MAKE) BUILD=release OUTPUT=$(CURDIR)/$@ BUILD_LIBS="-lctrpf -lctru" WL=--strip-discarded,--strip-debug, \
	BUILD_CFLAGS="-DNDEBUG=1 -O2 -fomit-frame-pointer" DEPSDIR=$(CURDIR)/release \
	--no-print-directory -C release -f $(CURDIR)/Makefile

$(TARGET)-debug.3gx : debug
	@$(MAKE) BUILD=debug OUTPUT=$(CURDIR)/$@ BUILD_LIBS="-lctrpfd -lctrud" BUILD_CFLAGS="-DDEBUG=1 -Og" G=-g \
	DEPSDIR=$(CURDIR)/debug --no-print-directory -C debug -f $(CURDIR)/Makefile

clean:
	@echo clean ...
	@rm -fr release debug host-build *.elf *.3gx

#---------------------------------------------------------------------------------
else
#---------------------------------------------------------------------------------
DEPENDS	:=	$(OFILES:.o=.d)

$(OUTPUT) : $(basename $(OUTPUT)).elf
$(basename $(OUTPUT)).elf : $(OFILES)

%.3gx: %.elf
	@echo creating $(notdir $@)
	@3gxtool -s $< $(TOPDIR)/$(PSF) $@

-include $(DEPENDS)
#---------------------------------------------------------------------------------
endif

endif

#---------------------------------------------------------------------------------
# Host checks (no devkitARM needed). Kept last so it is never the default goal.
#---------------------------------------------------------------------------------
.PHONY: host-test
host-test:
	@mkdir -p $(HOST_OUT)
	$(HOST_CXX) -std=c++17 -O2 -Wall -Wextra -Werror -I$(CURDIR)/include \
		$(CURDIR)/src/follower_core.cpp $(CURDIR)/src/follower_runtime.cpp $(CURDIR)/tests/test_core.cpp \
		-o $(HOST_OUT)/test_core
	$(HOST_CXX) -std=c++17 -fsyntax-only -Wall -Wextra -I$(CURDIR)/tests/ctrpf_stub -I$(CURDIR)/include \
		$(CURDIR)/src/main.cpp
	$(HOST_OUT)/test_core
