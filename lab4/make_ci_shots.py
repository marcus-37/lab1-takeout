from PIL import Image

src1 = r'C:\Users\marcus\AppData\Local\Temp\opencode\gh_actions.png'   # run summary
src2 = r'C:\Users\marcus\AppData\Local\Temp\opencode\gh_job3.png'      # job steps
out1 = r'D:\codes\wry\lab1-takeout\lab4\test\ci\actions_success.png'
out2 = r'D:\codes\wry\lab1-takeout\lab4\test\ci\actions_steps.png'

im1 = Image.open(src1).convert('RGB')
im1.save(out1, optimize=True)
print('summary', im1.size)

im2 = Image.open(src2).convert('RGB')
w, h = im2.size
im2 = im2.crop((0, 0, int(w * 0.75), int(h * 0.62)))
im2 = im2.resize((1400, int(1400 * im2.size[1] / im2.size[0])), Image.LANCZOS)
im2.save(out2, optimize=True)
print('steps', im2.size)
